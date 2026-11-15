"""Where uploaded and generated files live (resumes, tailored files, PDFs). Two places, same four operations,
so nothing else in the app has to know which one is used (settings.storage_backend):

  local  a private folder on this computer (settings.storage_dir): for the laptop and the tests
  s3     a private, encrypted Amazon S3 bucket (settings.s3_bucket): for the website on AWS (Stage 9)

Safety rules:
- File names on disk are random (never the name the user gave), so a crafted name like "../../.env"
  can't reach other folders, and names reveal nothing.
- Each user has their own sub-folder; deleting an account deletes the folder.
- Files are readable only by this computer's user account (permissions 600), and are never served
  directly by a web server: the API checks who is asking first.
"""
import os
import re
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


KEY_RE = re.compile(r"u\d+/[0-9a-f]{32}\.[a-z]{2,4}")


class S3FileStore:
    """The same operations on an S3 bucket. The bucket blocks all public access; every object is also
    encrypted at rest (SSE-S3). The server gets its permission from the EC2 machine's IAM role, so no AWS
    keys are stored anywhere in the app or its settings."""

    def __init__(self, bucket: str, region: str | None = None, client=None):
        import boto3   # only needed on AWS
        self.bucket = bucket
        self.s3 = client or boto3.client("s3", region_name=region)

    @staticmethod
    def _check(key: str) -> str:
        if not KEY_RE.fullmatch(key):   # keys are made by save(); this is a second line of defense
            raise ValueError("not a storage key")
        return key

    def save(self, user_id: int, data: bytes, extension: str) -> str:
        key = f"u{user_id}/{secrets.token_hex(16)}.{extension}"
        # IfNoneMatch="*": fail rather than overwrite, should a random name ever repeat.
        self.s3.put_object(Bucket=self.bucket, Key=key, Body=data, ServerSideEncryption="AES256", IfNoneMatch="*")
        return key

    def read(self, key: str) -> bytes:
        return self.s3.get_object(Bucket=self.bucket, Key=self._check(key))["Body"].read()

    def delete(self, key: str) -> None:
        self.s3.delete_object(Bucket=self.bucket, Key=self._check(key))

    def delete_user(self, user_id: int) -> None:
        """Remove every file a user has (used when they delete their account)."""
        pages = self.s3.get_paginator("list_objects_v2").paginate(Bucket=self.bucket, Prefix=f"u{user_id}/")
        for page in pages:
            keys = [{"Key": o["Key"]} for o in page.get("Contents", [])]
            if keys:
                self.s3.delete_objects(Bucket=self.bucket, Delete={"Objects": keys, "Quiet": True})


Store = FileStore | S3FileStore


@lru_cache
def get_store() -> Store:
    s = get_settings()
    if s.storage_backend == "s3":
        return S3FileStore(s.s3_bucket, s.aws_region)
    return FileStore(s.storage_dir)
