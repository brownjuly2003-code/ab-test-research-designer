from __future__ import annotations

import os
import stat
import tempfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from app.backend.app.evidence._common import (
    SHA256_RE,
    sha256_hex,
)
from app.backend.app.evidence._common import (
    fsync_directory as _fsync_directory,
)
from app.backend.app.evidence.abx import MAX_MEMBER_BYTES


class ArtifactStoreCorruptionError(RuntimeError):
    """Raised when content-addressed bytes are missing or no longer match."""


@dataclass(frozen=True, slots=True)
class ArtifactObjectSnapshot:
    """One canonical CAS object observed during a bounded cleanup scan."""

    storage_key: str
    size: int
    modified_ns: int


@dataclass(frozen=True, slots=True)
class ArtifactObjectPage:
    """A deterministic bounded page of canonical CAS objects."""

    objects: tuple[ArtifactObjectSnapshot, ...]
    next_cursor: str | None


def _storage_key(digest: str) -> str:
    if SHA256_RE.fullmatch(digest) is None:
        raise ValueError("artifact digest must be a lowercase SHA-256 identity")
    hexadecimal = digest.removeprefix("sha256:")
    return f"sha256/{hexadecimal[:2]}/{hexadecimal}"


def _digest_from_storage_key(storage_key: str) -> str:
    parts = PurePosixPath(storage_key).parts
    if len(parts) != 3 or parts[0] != "sha256":
        raise ValueError("artifact storage key is not canonical")
    digest = f"sha256:{parts[2]}"
    if _storage_key(digest) != storage_key or parts[1] != parts[2][:2]:
        raise ValueError("artifact storage key is not canonical")
    return digest


def _touch(path: Path) -> None:
    if os.utime in os.supports_follow_symlinks:
        os.utime(path, None, follow_symlinks=False)
    else:
        os.utime(path, None)


class FileArtifactStore:
    """Same-volume atomic content-addressed storage for immutable artifact bytes."""

    def __init__(self, root: str | Path) -> None:
        requested_root = Path(root)
        if requested_root.exists() and requested_root.is_symlink():
            raise ValueError("artifact root must not be a symlink")
        requested_root.mkdir(parents=True, exist_ok=True)
        self._root = requested_root.resolve()

    def put(self, payload: bytes, *, expected_digest: str) -> str:
        if len(payload) > MAX_MEMBER_BYTES:
            raise ValueError("artifact payload exceeds the ABX member-size limit")
        if sha256_hex(payload) != expected_digest:
            raise ValueError("artifact payload does not match its expected digest")
        storage_key = _storage_key(expected_digest)
        destination = self._root / Path(storage_key)
        destination.parent.mkdir(parents=True, exist_ok=True)
        if destination.exists():
            self.get(
                storage_key,
                expected_digest=expected_digest,
                expected_size=len(payload),
            )
            _touch(destination)
            return storage_key

        descriptor, temporary_name = tempfile.mkstemp(
            prefix=f".{destination.name}.",
            suffix=".tmp",
            dir=destination.parent,
        )
        temporary = Path(temporary_name)
        try:
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            try:
                os.link(temporary, destination)
            except FileExistsError:
                pass
            _fsync_directory(destination.parent)
        finally:
            temporary.unlink(missing_ok=True)

        self.get(
            storage_key,
            expected_digest=expected_digest,
            expected_size=len(payload),
        )
        return storage_key

    def get(
        self,
        storage_key: str,
        *,
        expected_digest: str,
        expected_size: int,
    ) -> bytes:
        expected_key = _storage_key(expected_digest)
        if storage_key != expected_key:
            raise ArtifactStoreCorruptionError(
                f"artifact storage key does not match {expected_digest}"
            )
        path = self._root / Path(storage_key)
        try:
            stat_result = path.lstat()
        except FileNotFoundError as error:
            raise ArtifactStoreCorruptionError(
                f"artifact payload is missing for {expected_digest}"
            ) from error
        if path.is_symlink() or not path.is_file():
            raise ArtifactStoreCorruptionError(
                f"artifact payload is not a regular file for {expected_digest}"
            )
        if stat_result.st_size != expected_size or expected_size > MAX_MEMBER_BYTES:
            raise ArtifactStoreCorruptionError(
                f"artifact size does not match {expected_digest}"
            )
        payload = path.read_bytes()
        if len(payload) != expected_size or sha256_hex(payload) != expected_digest:
            raise ArtifactStoreCorruptionError(
                f"artifact bytes do not match {expected_digest}"
            )
        return payload

    def scan_objects(
        self,
        *,
        max_objects: int,
        after_storage_key: str | None = None,
    ) -> ArtifactObjectPage:
        """Return at most 500 canonical objects without following symlinks."""

        if (
            isinstance(max_objects, bool)
            or max_objects < 1
            or max_objects > 500
        ):
            raise ValueError("max_objects must be between 1 and 500")
        if after_storage_key is not None:
            _digest_from_storage_key(after_storage_key)

        sha256_root = self._root / "sha256"
        try:
            root_stat = sha256_root.lstat()
        except FileNotFoundError:
            return ArtifactObjectPage(objects=(), next_cursor=None)
        if not stat.S_ISDIR(root_stat.st_mode) or sha256_root.is_symlink():
            raise ArtifactStoreCorruptionError(
                "artifact sha256 namespace is not a regular directory"
            )

        snapshots: list[ArtifactObjectSnapshot] = []
        page_is_full = False
        for shard in sorted(sha256_root.iterdir(), key=lambda path: path.name):
            if len(shard.name) != 2 or any(
                character not in "0123456789abcdef" for character in shard.name
            ):
                continue
            try:
                shard_stat = shard.lstat()
            except FileNotFoundError:
                continue
            if not stat.S_ISDIR(shard_stat.st_mode) or shard.is_symlink():
                raise ArtifactStoreCorruptionError(
                    f"artifact shard is not a regular directory: {shard.name}"
                )
            for object_path in sorted(shard.iterdir(), key=lambda path: path.name):
                storage_key = object_path.relative_to(self._root).as_posix()
                try:
                    _digest_from_storage_key(storage_key)
                except ValueError:
                    continue
                if (
                    after_storage_key is not None
                    and storage_key <= after_storage_key
                ):
                    continue
                try:
                    object_stat = object_path.lstat()
                except FileNotFoundError:
                    continue
                if not stat.S_ISREG(object_stat.st_mode) or object_path.is_symlink():
                    raise ArtifactStoreCorruptionError(
                        f"artifact object is not a regular file: {storage_key}"
                    )
                snapshots.append(
                    ArtifactObjectSnapshot(
                        storage_key=storage_key,
                        size=object_stat.st_size,
                        modified_ns=object_stat.st_mtime_ns,
                    )
                )
                if len(snapshots) > max_objects:
                    page_is_full = True
                    break
            if page_is_full:
                break

        objects = tuple(snapshots[:max_objects])
        return ArtifactObjectPage(
            objects=objects,
            next_cursor=(objects[-1].storage_key if page_is_full else None),
        )

    def delete_if_unchanged(
        self,
        snapshot: ArtifactObjectSnapshot,
        *,
        modified_before_ns: int,
    ) -> int | None:
        """Delete one stale snapshot, or retain it if disk state has changed."""

        _digest_from_storage_key(snapshot.storage_key)
        object_path = self._root / Path(snapshot.storage_key)
        try:
            object_stat = object_path.lstat()
        except FileNotFoundError:
            return None
        if not stat.S_ISREG(object_stat.st_mode) or object_path.is_symlink():
            raise ArtifactStoreCorruptionError(
                f"artifact object is not a regular file: {snapshot.storage_key}"
            )
        if (
            object_stat.st_size != snapshot.size
            or object_stat.st_mtime_ns != snapshot.modified_ns
            or object_stat.st_mtime_ns > modified_before_ns
        ):
            return None
        try:
            object_path.unlink()
        except FileNotFoundError:
            return None
        _fsync_directory(object_path.parent)
        return object_stat.st_size


__all__ = [
    "ArtifactObjectPage",
    "ArtifactObjectSnapshot",
    "ArtifactStoreCorruptionError",
    "FileArtifactStore",
]
