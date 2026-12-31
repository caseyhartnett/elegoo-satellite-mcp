"""Opt-in live Windows end-to-end smoke test against ELEGOO SatelLite + UVtoolsCmd.

Run outside sandbox on an interactive Windows desktop:
    uv run pytest -m live -v
"""

from __future__ import annotations

from pathlib import Path

import pytest

from elegoo_satellite_mcp.config import AppConfig
from elegoo_satellite_mcp.uia.actions import (
    apply_auto_supports,
    dismiss_modal_dialog,
    export_sliced_file,
    import_model_file,
    manage_plate_parts,
    orient_and_arrange_parts,
    run_cavity_check,
    trigger_slice,
)
from elegoo_satellite_mcp.uia.state import collect_doctor_report, read_live_plate_state
from elegoo_satellite_mcp.uia.window import is_interactive_desktop_accessible, launch_satellite_process
from elegoo_satellite_mcp.uia.worker import get_uia_worker
from elegoo_satellite_mcp.uvtools.runner import UVtoolsRunner

SAMPLE_STL = Path(__file__).parent / "fixtures" / "sample_cube.stl"


@pytest.mark.live
@pytest.mark.asyncio
async def test_live_end_to_end_pipeline(tmp_path: Path) -> None:
    cfg = AppConfig.load()
    if not is_interactive_desktop_accessible() or cfg.satellite_exe is None:
        pytest.skip("Interactive Windows desktop or ELEGOO SatelLite.exe not available.")

    worker = get_uia_worker()
    uv = UVtoolsRunner(cfg)

    uv_ver = await uv.get_version()
    doc = await worker.run(collect_doctor_report, cfg, uv_ver)
    assert doc["healthy"] is True

    launch_res = await worker.run(launch_satellite_process, cfg, worker_timeout_s=45.0)
    assert launch_res["ok"] is True

    # Clear any startup restore or delete-confirmation modal if open
    if launch_res.get("dialogs"):
        await worker.run(dismiss_modal_dialog, "No")
        await worker.run(dismiss_modal_dialog, "Yes")

    # Start from a clean plate
    await worker.run(manage_plate_parts, cfg, "clear_all")

    imp = await worker.run(
        import_model_file,
        cfg,
        str(SAMPLE_STL),
        placement="auto",
        worker_timeout_s=45.0,
    )
    assert imp["ok"] is True
    assert "sample_cube" in imp["parts_after"]

    oa = await worker.run(
        orient_and_arrange_parts,
        cfg,
        auto_orient=True,
        arrange=True,
        worker_timeout_s=60.0,
    )
    assert oa["ok"] is True

    sup = await worker.run(
        apply_auto_supports,
        cfg,
        exit_support_mode=True,
        worker_timeout_s=120.0,
    )
    assert sup["ok"] is True

    cav = await worker.run(run_cavity_check, cfg, worker_timeout_s=60.0)
    assert cav["ok"] is True

    slc = await worker.run(trigger_slice, cfg, timeout_s=120.0, worker_timeout_s=135.0)
    assert slc["ok"] is True
    assert (slc["telemetry"]["layers"] or 0) > 0

    out_goo = tmp_path / "smoke_export.goo"
    exp = await worker.run(
        export_sliced_file,
        cfg,
        str(out_goo),
        overwrite=True,
        worker_timeout_s=120.0,
    )
    assert exp["ok"] is True
    assert out_goo.is_file() and out_goo.stat().st_size > 0

    if cfg.uvtools_cmd is not None:
        insp = await uv.inspect_slice(str(out_goo))
        assert insp["ok"] is True
        assert (insp["summary"]["layer_count"] or 0) > 0

        patched = await uv.patch_params(str(out_goo), {"ExposureTime": 1.75})
        assert patched["ok"] is True
        assert Path(patched["output_path"]).is_file()

    # Leave SatelLite with an empty plate and zero blocking modals
    await worker.run(manage_plate_parts, cfg, "clear_all")
    final_state = await worker.run(read_live_plate_state, cfg)
    assert final_state["ok"] is True
    assert final_state["dialogs"] == []
