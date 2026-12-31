"""Pure-Python parser for Qt compiled translation (``.qm``) files.

Reads ELEGOO SatelLite's locally installed ``Language_*.qm`` and Qt ``qt_*.qm``
translation binaries at runtime using only the Python standard library so no
proprietary translation assets need to be bundled in this repository.
"""

from __future__ import annotations

import struct
from pathlib import Path
from typing import Final

# Official Qt .qm 16-byte magic header (big-endian)
QM_MAGIC: Final[bytes] = (
    b"\x3c\xb8\x64\x18\xca\xef\x9c\x95\xcd\x21\x1c\xbf\x60\xa1\xbd\xdd"
)

# Qt .qm section tags
_SECTION_MESSAGES: Final[int] = 0x69

# Qt .qm message entry tags
_TAG_END: Final[int] = 0x01
_TAG_SOURCE_TEXT_16: Final[int] = 0x02
_TAG_TRANSLATION: Final[int] = 0x03
_TAG_CONTEXT_16: Final[int] = 0x04
_TAG_HASH: Final[int] = 0x05
_TAG_SOURCE_TEXT: Final[int] = 0x06
_TAG_CONTEXT: Final[int] = 0x07
_TAG_COMMENT: Final[int] = 0x08
_TAG_OBSOLETE_1: Final[int] = 0x09

_NULL_LEN: Final[int] = 0xFFFFFFFF

# In-memory cache keyed by (resolved_path, mtime_ns)
_QM_CACHE: dict[tuple[Path, int], dict[tuple[str, str], str]] = {}


def unescape_qt_text(text: str) -> str:
    """Normalize Qt ``&&`` mnemonic escapes to literal ``&`` as rendered in UIA.

    Args:
        text: Raw translation string from a ``.qm`` message record.

    Returns:
        Display string with ``&&`` converted to ``&``.
    """
    return text.replace("&&", "&")


def strip_label_colon(text: str) -> str:
    """Strip trailing ASCII or full-width CJK colons and surrounding whitespace.

    Args:
        text: Label string such as ``"Vertices:"`` or ``"顶点数："``.

    Returns:
        Normalized label text without trailing colon characters.
    """
    return text.strip().rstrip(":：").strip()


def parse_qm_bytes(data: bytes) -> dict[tuple[str, str], str]:
    """Parse raw Qt ``.qm`` binary bytes into a ``(context, source) -> translation`` map.

    Args:
        data: Raw bytes of a compiled Qt ``.qm`` file.

    Returns:
        Mapping of ``(context, source_text)`` to the primary decoded translation
        string (with Qt ``&&`` unescaped).

    Raises:
        ValueError: If ``data`` does not start with the Qt ``.qm`` magic header
            or contains malformed section/message framing.
    """
    if len(data) < len(QM_MAGIC) or data[: len(QM_MAGIC)] != QM_MAGIC:
        raise ValueError("Invalid Qt .qm header magic.")

    pos = len(QM_MAGIC)
    messages_blob: bytes | None = None
    total_len = len(data)

    while pos + 5 <= total_len:
        sec_tag = data[pos]
        sec_len = struct.unpack_from(">I", data, pos + 1)[0]
        pos += 5
        if pos + sec_len > total_len:
            raise ValueError(f"Truncated .qm section 0x{sec_tag:02x} (length {sec_len}).")
        if sec_tag == _SECTION_MESSAGES:
            messages_blob = data[pos : pos + sec_len]
        pos += sec_len

    if not messages_blob:
        return {}

    return _parse_messages_section(messages_blob)


def parse_qm_file(path: Path) -> dict[tuple[str, str], str]:
    """Read and cache a Qt ``.qm`` translation file from disk.

    Args:
        path: Path to a ``.qm`` file.

    Returns:
        Cached mapping of ``(context, source_text)`` to translated string, or an
        empty dict if the file cannot be read or parsed.
    """
    try:
        resolved = path.expanduser().resolve()
        stat = resolved.stat()
    except OSError:
        return {}

    cache_key = (resolved, stat.st_mtime_ns)
    cached = _QM_CACHE.get(cache_key)
    if cached is not None:
        return cached

    try:
        parsed = parse_qm_bytes(resolved.read_bytes())
    except (OSError, ValueError):
        return {}

    # Evict stale entries for the same path before caching
    for existing_key in [k for k in _QM_CACHE if k[0] == resolved]:
        _QM_CACHE.pop(existing_key, None)
    _QM_CACHE[cache_key] = parsed
    return parsed


def build_qm_bytes(entries: dict[tuple[str, str], str]) -> bytes:
    """Serialize ``(context, source) -> translation`` pairs into valid Qt ``.qm`` bytes.

    Primarily useful for creating synthetic, MIT-clean test fixtures without
    committing proprietary ``.qm`` files.

    Args:
        entries: Mapping of ``(context, source_text)`` to translated string.

    Returns:
        Binary Qt ``.qm`` payload readable by :func:`parse_qm_bytes`.
    """
    msg_buf = bytearray()
    for (ctx, src), translation in entries.items():
        ctx_bytes = ctx.encode("utf-8")
        src_bytes = src.encode("utf-8")
        tr_bytes = translation.encode("utf-16-be")

        msg_buf.append(_TAG_TRANSLATION)
        msg_buf.extend(struct.pack(">I", len(tr_bytes)))
        msg_buf.extend(tr_bytes)

        msg_buf.append(_TAG_SOURCE_TEXT)
        msg_buf.extend(struct.pack(">I", len(src_bytes)))
        msg_buf.extend(src_bytes)

        msg_buf.append(_TAG_CONTEXT)
        msg_buf.extend(struct.pack(">I", len(ctx_bytes)))
        msg_buf.extend(ctx_bytes)

        msg_buf.append(_TAG_END)

    out = bytearray(QM_MAGIC)
    out.append(_SECTION_MESSAGES)
    out.extend(struct.pack(">I", len(msg_buf)))
    out.extend(msg_buf)
    return bytes(out)


def clear_qm_cache() -> None:
    """Clear the in-memory parsed ``.qm`` cache."""
    _QM_CACHE.clear()


def _parse_messages_section(blob: bytes) -> dict[tuple[str, str], str]:
    """Decode all message records from a Qt ``.qm`` ``0x69`` Messages section."""
    out: dict[tuple[str, str], str] = {}
    p = 0
    end = len(blob)

    while p < end:
        ctx = ""
        src = ""
        translations: list[str] = []

        while p < end:
            tag = blob[p]
            p += 1
            if tag == _TAG_END:
                break
            if tag == _TAG_HASH:
                if p + 4 > end:
                    raise ValueError("Truncated .qm hash field.")
                p += 4
                continue
            if tag in (_TAG_TRANSLATION, _TAG_SOURCE_TEXT_16, _TAG_CONTEXT_16):
                if p + 4 > end:
                    raise ValueError(f"Truncated .qm UTF-16 length for tag {tag}.")
                length = struct.unpack_from(">I", blob, p)[0]
                p += 4
                if length != _NULL_LEN:
                    if p + length > end:
                        raise ValueError(f"Truncated .qm UTF-16 payload for tag {tag}.")
                    val = blob[p : p + length].decode("utf-16-be", errors="replace")
                    p += length
                    if tag == _TAG_TRANSLATION:
                        translations.append(val)
                    elif tag == _TAG_SOURCE_TEXT_16 and not src:
                        src = val
                    elif tag == _TAG_CONTEXT_16 and not ctx:
                        ctx = val
                continue
            if tag in (_TAG_SOURCE_TEXT, _TAG_CONTEXT, _TAG_COMMENT, _TAG_OBSOLETE_1):
                if p + 4 > end:
                    raise ValueError(f"Truncated .qm UTF-8 length for tag {tag}.")
                length = struct.unpack_from(">I", blob, p)[0]
                p += 4
                if length != _NULL_LEN:
                    if p + length > end:
                        raise ValueError(f"Truncated .qm UTF-8 payload for tag {tag}.")
                    val = blob[p : p + length].decode("utf-8", errors="replace")
                    p += length
                    if tag == _TAG_SOURCE_TEXT:
                        src = val
                    elif tag == _TAG_CONTEXT:
                        ctx = val
                continue
            raise ValueError(f"Unknown Qt .qm message tag 0x{tag:02x} at offset {p - 1}.")

        if src or ctx:
            chosen = translations[0] if translations else src
            out[(ctx, src)] = unescape_qt_text(chosen)

    return out


__all__ = [
    "QM_MAGIC",
    "build_qm_bytes",
    "clear_qm_cache",
    "parse_qm_bytes",
    "parse_qm_file",
    "strip_label_colon",
    "unescape_qt_text",
]
