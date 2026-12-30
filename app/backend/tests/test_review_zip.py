from __future__ import annotations

import random
import struct
import zipfile
from pathlib import Path

import pytest

from app.backend.app.evidence.review_zip import review_files

_FILES = {
    "analysis.tmk": b"synthetic-analysis",
    "decision.tmk": b"synthetic-decision",
    "review.md": b"# Synthetic review\n",
}


def _archive(path: Path, files: dict[str, bytes] = _FILES, *, compression: int = zipfile.ZIP_STORED) -> Path:
    with zipfile.ZipFile(path, "w", compression=compression) as archive:
        for name, payload in files.items():
            archive.writestr(name, payload)
    return path


def test_review_zip_yields_only_the_three_files_and_cleans_up(tmp_path: Path) -> None:
    source = _archive(tmp_path / "review.zip")
    with review_files(source) as directory:
        assert directory != source.parent
        assert {file.name: file.read_bytes() for file in directory.iterdir()} == _FILES
    assert not directory.exists()
    assert source.is_file()


def test_review_zip_cleans_up_and_preserves_caller_error(tmp_path: Path) -> None:
    source = _archive(tmp_path / "review.zip")
    with pytest.raises(ValueError, match="caller error"), review_files(source) as directory:
        raise ValueError("caller error")
    assert not directory.exists()


@pytest.mark.parametrize("content", [None, b"secret invalid ZIP"])
def test_review_zip_reports_input_errors_without_echoing_the_path(tmp_path: Path, content: bytes | None) -> None:
    source = tmp_path / "secret-review.zip"
    if content is not None:
        source.write_bytes(content)
    with pytest.raises(ValueError, match="review ZIP") as error, review_files(source):
        pytest.fail("invalid ZIP was opened")
    assert "secret" not in str(error.value)
    assert str(tmp_path) not in str(error.value)


@pytest.mark.parametrize("names", [
    ["analysis.tmk", "review.md"],
    ["analysis.tmk", "decision.tmk", "../review.md"],
    ["analysis.tmk", "decision.tmk", "Review.md"],
    ["analysis.tmk", "decision.tmk", "review.md", "extra"],
])
def test_review_zip_rejects_wrong_member_names(tmp_path: Path, names: list[str]) -> None:
    source = _archive(tmp_path / "review.zip", dict.fromkeys(names, b"content"))
    with pytest.raises(ValueError, match="review ZIP"), review_files(source):
        pytest.fail("wrong inventory was opened")


def test_review_zip_rejects_duplicate_names(tmp_path: Path) -> None:
    source = tmp_path / "review.zip"
    with zipfile.ZipFile(source, "w") as archive:
        archive.writestr("analysis.tmk", b"one")
        archive.writestr("review.md", b"report")
        with pytest.warns(UserWarning, match="Duplicate name"):
            archive.writestr("analysis.tmk", b"two")
    with pytest.raises(ValueError, match="review ZIP"), review_files(source):
        pytest.fail("duplicate members were opened")


def test_review_zip_rejects_a_zip64_directory_override(tmp_path: Path) -> None:
    source = _archive(tmp_path / "review.zip")
    original = source.read_bytes()
    records, end = original[:-22], original[-22:]
    size, offset = struct.unpack_from("<II", end, 12)
    zip64_end = struct.pack("<4sQ2H2I4Q", b"PK\x06\x06", 44, 45, 45, 0, 0, 3, 3, size, offset)
    zip64_locator = struct.pack("<4sIQI", b"PK\x06\x07", 0, len(records), 1)
    source.write_bytes(records + zip64_end + zip64_locator + end)
    with pytest.raises(ValueError, match="review ZIP"), review_files(source):
        pytest.fail("ZIP64 directory override was opened")


def test_review_zip_rejects_bad_crc(tmp_path: Path) -> None:
    source = _archive(tmp_path / "review.zip")
    source.write_bytes(source.read_bytes().replace(b"synthetic-analysis", b"corrupted-analysis"))
    with pytest.raises(ValueError, match="review ZIP"), review_files(source):
        pytest.fail("corrupted member was opened")


def test_review_zip_bounds_input_size(tmp_path: Path) -> None:
    source = _archive(tmp_path / "review.zip", {**_FILES, "review.md": b"a" * (1024 * 1024)})
    with pytest.raises(ValueError, match="1 MiB"), review_files(source):
        pytest.fail("oversized ZIP was opened")


def test_review_zip_bounds_expanded_size(tmp_path: Path) -> None:
    noise = random.Random(0).randbytes(513 * 1024)
    expanded = b"".join(noise[index:index + 1024] * 2 for index in range(0, len(noise), 1024))
    source = _archive(tmp_path / "review.zip", {**_FILES, "review.md": expanded}, compression=zipfile.ZIP_DEFLATED)
    assert source.stat().st_size < 1024 * 1024
    with pytest.raises(ValueError, match="1 MiB"), review_files(source):
        pytest.fail("oversized members were opened")
