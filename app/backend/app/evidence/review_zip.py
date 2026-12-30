"""Read the three fixed files from a downloaded review handoff."""

from __future__ import annotations

import io
import struct
import zipfile
import zlib
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from app.backend.app.evidence.abx.zip_safety import _archive_preflight, _read_member

_MEMBER_NAMES = ("analysis.tmk", "decision.tmk", "review.md")
_MAX_BYTES = 1024 * 1024
_INVALID_ZIP = "Invalid review ZIP. Expected analysis.tmk, decision.tmk, and review.md within 1 MiB."
# The producer writes three classic ZIP directory entries with no extra fields or comments.
_DIRECTORY_BYTES = sum(46 + len(name) for name in _MEMBER_NAMES)


def _copy_members(payload: bytes, directory: Path) -> None:
    # ZipFile scans and allocates the directory on open. Check its size first.
    end_record = payload[-22:]
    if (
        len(end_record) != 22
        or end_record[:4] != b"PK\x05\x06"
        or end_record[20:] != b"\x00\x00"
        or int.from_bytes(end_record[12:16], "little") != _DIRECTORY_BYTES
        # A ZIP64 locator would allow ZipFile to use a different directory size.
        or payload[-42:-38] == b"PK\x06\x07"
    ):
        raise ValueError(_INVALID_ZIP)

    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        infos = archive.infolist()
        if (
            len(infos) != len(_MEMBER_NAMES)
            or {info.orig_filename for info in infos} != set(_MEMBER_NAMES)
            or sum(info.file_size for info in infos) > _MAX_BYTES
            or _archive_preflight(archive)
        ):
            raise ValueError(_INVALID_ZIP)
        for name in _MEMBER_NAMES:
            (directory / name).write_bytes(_read_member(archive, archive.getinfo(name)))


@contextmanager
def review_files(archive: Path | bytes) -> Iterator[Path]:
    """Yield a temporary handoff directory. Invalid or unreadable ZIPs raise ValueError."""
    if isinstance(archive, bytes):
        payload = archive
    else:
        try:
            with archive.open("rb") as source:
                payload = source.read(_MAX_BYTES + 1)
        except (OSError, ValueError):
            raise ValueError("Cannot read the review ZIP.") from None
    if len(payload) > _MAX_BYTES:
        raise ValueError("The review ZIP exceeds 1 MiB.")

    with TemporaryDirectory(prefix="trialmark-review-zip-") as temporary_directory:
        directory = Path(temporary_directory)
        try:
            _copy_members(payload, directory)
        except (OSError, ValueError, RuntimeError, EOFError, struct.error, zipfile.BadZipFile, zlib.error):
            raise ValueError(_INVALID_ZIP) from None
        yield directory
