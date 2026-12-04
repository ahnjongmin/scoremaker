"""Object storage abstraction. Phase 1 ships the local filesystem backend (DECISIONS D-008).

Keys are generated server-side only (never from user filenames) and confined to the storage root.
Files are served exclusively through authenticated API endpoints that check ownership.
"""

from __future__ import annotations

import hashlib
import re
import shutil
from functools import lru_cache
from pathlib import Path
from typing import BinaryIO, Protocol

from app.config import get_settings

_KEY_RE = re.compile(r"^[a-z0-9][a-z0-9/_.-]{0,500}$")
CHUNK = 1024 * 1024


class StorageError(Exception):
    pass


class SizeLimitExceeded(StorageError):
    pass


class Storage(Protocol):
    def save_stream(self, key: str, src: BinaryIO, max_bytes: int | None = None) -> tuple[int, str]: ...
    def save_bytes(self, key: str, data: bytes) -> tuple[int, str]: ...
    def path(self, key: str) -> Path: ...
    def exists(self, key: str) -> bool: ...
    def delete(self, key: str) -> None: ...
    def delete_prefix(self, prefix: str) -> None: ...


class LocalStorage:
    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _resolve(self, key: str) -> Path:
        if not _KEY_RE.match(key) or ".." in key.split("/"):
            raise StorageError(f"invalid storage key: {key!r}")
        p = (self.root / key).resolve()
        if self.root not in p.parents:
            raise StorageError("storage key escapes root")
        return p

    def save_stream(self, key: str, src: BinaryIO, max_bytes: int | None = None) -> tuple[int, str]:
        dest = self._resolve(key)
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_suffix(dest.suffix + ".part")
        h, size = hashlib.sha256(), 0
        try:
            with tmp.open("wb") as out:
                while chunk := src.read(CHUNK):
                    size += len(chunk)
                    if max_bytes is not None and size > max_bytes:
                        raise SizeLimitExceeded()
                    h.update(chunk)
                    out.write(chunk)
            tmp.replace(dest)
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
        return size, h.hexdigest()

    def save_bytes(self, key: str, data: bytes) -> tuple[int, str]:
        import io

        return self.save_stream(key, io.BytesIO(data))

    def path(self, key: str) -> Path:
        return self._resolve(key)

    def exists(self, key: str) -> bool:
        return self._resolve(key).is_file()

    def delete(self, key: str) -> None:
        self._resolve(key).unlink(missing_ok=True)

    def delete_prefix(self, prefix: str) -> None:
        p = self._resolve(prefix.rstrip("/"))
        if p.is_dir():
            shutil.rmtree(p)


@lru_cache
def get_storage() -> Storage:
    return LocalStorage(get_settings().storage_dir)
