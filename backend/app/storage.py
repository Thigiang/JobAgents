"""Where uploaded files live. For now a private folder on this computer (settings.storage_dir); at launch
the same four operations will be backed by cloud storage (Stage 9), so nothing else has to change.

Safety rules:
- File names on disk are random (never the name the user gave), so a crafted name like "../../.env"
  can't reach other folders, and names reveal nothing.
- Each user has their own sub-folder; deleting an account deletes the folder.
- Files are readable only by this computer's user account (permissions 600), and are never served
  directly by a web server: the API checks who is asking first.
"""
import os
import secrets
import shutil
from functools import lru_cache
from pathlib import Path

from .config import get_settings


class FileStore:
    def __init__(self, root: Path):
        self.root = root.resolve()

    def _path(self, key: str) -> Path:
        path = (self.root / key).resolve()
        if self.root not in path.parents:  # keys are made by save(); this is a second line of defense
            raise ValueError("storage key outside the storage folder")
        return path

    def save(self, user_id: int, data: bytes, extension: str) -> str:
        """Store the bytes under a new random name and return its key, e.g. "u12/3f9a….docx"."""
        key = f"u{user_id}/{secrets.token_hex(16)}.{extension}"
        path = self._path(key)
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)  # private to this computer account
        path.parent.mkdir(mode=0o700, exist_ok=True)
        # O_EXCL: fail rather than overwrite, should a random name ever repeat.
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        return key

    def read(self, key: str) -> bytes:
        return self._path(key).read_bytes()

    def delete(self, key: str) -> None:
        self._path(key).unlink(missing_ok=True)

    def delete_user(self, user_id: int) -> None:
        """Remove every file a user has (used when they delete their account)."""
        shutil.rmtree(self._path(f"u{user_id}"), ignore_errors=True)


@lru_cache
def get_store() -> FileStore:
    return FileStore(get_settings().storage_dir)
