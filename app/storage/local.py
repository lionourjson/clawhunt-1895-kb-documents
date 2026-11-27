"""Local-disk object-storage pile.

Writes files under ``root_dir`` joined with the key.  The key is built by
app.kb.filename.storage_key (path traversal already cleaned), and this class
defends again anyway: the resolved path must stay inside ``root_dir``.

Root directory comes from KB_STORAGE_DIR (app/config.py) — configuration only
from environment variables, no absolute machine paths committed.
"""
import os
import shutil
from typing import BinaryIO

from app.config import STORAGE_DIR


class LocalDiskStorage:
    def __init__(self, root_dir: str | None = None) -> None:
        self.root_dir = os.path.abspath(root_dir or STORAGE_DIR)

    def _path_for(self, key: str) -> str:
        target = os.path.abspath(os.path.join(self.root_dir, *key.split("/")))
        if not target.startswith(self.root_dir + os.sep):
            raise ValueError(f"storage key escapes root directory: {key!r}")
        return target

    def put_stream(self, key: str, source: BinaryIO) -> str:
        """Copy an upload in bounded chunks instead of buffering it in memory."""
        path = self._path_for(key)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        source.seek(0)
        with open(path, "wb") as fh:
            shutil.copyfileobj(source, fh, length=1024 * 1024)
        source.seek(0)
        return key

    def exists(self, key: str) -> bool:
        return os.path.isfile(self._path_for(key))

    def delete(self, key: str) -> None:
        """Remove an object during compensation; missing keys are already clean."""
        path = self._path_for(key)
        try:
            os.remove(path)
        except FileNotFoundError:
            return
