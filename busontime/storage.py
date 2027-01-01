"""One small storage interface with two versions: a local folder and an S3 bucket.

Everything else in the project works on keys such as "raw/date=2027-01-01/...", so the
same code runs on a laptop, in the tests and in Lambda.
"""

from __future__ import annotations

import hashlib
import os
import tempfile
from collections.abc import Iterator
from pathlib import Path
from typing import Protocol


class NotFound(KeyError):
    """The key does not exist."""


class Store(Protocol):
    def get(self, key: str) -> bytes: ...

    def put(
        self,
        key: str,
        body: bytes,
        content_type: str = "application/octet-stream",
        content_encoding: str | None = None,
        cache_control: str | None = None,
    ) -> None: ...

    def holds(self, key: str, body: bytes) -> bool:
        """Is this key already there with exactly these bytes?"""
        ...

    def list(self, prefix: str) -> Iterator[str]:
        """Keys under the prefix, in order."""
        ...


class LocalStore:
    def __init__(self, root: str | Path):
        self.root = Path(root)

    def _path(self, key: str) -> Path:
        # To S3 ".." is a name like any other. Here it must not lead anywhere either.
        if key.startswith("/") or ".." in key.split("/"):
            raise NotFound(key)
        return self.root / key

    def get(self, key: str) -> bytes:
        try:
            return self._path(key).read_bytes()
        except (FileNotFoundError, IsADirectoryError, NotADirectoryError):
            raise NotFound(key) from None

    def holds(self, key: str, body: bytes) -> bool:
        path = self._path(key)
        return path.is_file() and path.read_bytes() == body

    def put(self, key, body, content_type="", content_encoding=None, cache_control=None) -> None:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        # Write next to the target and rename, so a reader never sees half a file.
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-")
        with os.fdopen(fd, "wb") as f:
            f.write(body)
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)

    def list(self, prefix: str) -> Iterator[str]:
        # The prefix may end inside a file name, as in S3.
        folder = self.root / prefix.rpartition("/")[0]
        keys = (
            p.relative_to(self.root).as_posix()
            for p in folder.rglob("*")
            if p.is_file() and not p.name.startswith(".tmp-")
        )
        yield from sorted(k for k in keys if k.startswith(prefix))


class S3Store:
    def __init__(self, bucket: str, client=None):
        if client is None:
            import boto3

            client = boto3.client("s3")
        self.bucket = bucket
        self.client = client

    def get(self, key: str) -> bytes:
        try:
            return self.client.get_object(Bucket=self.bucket, Key=key)["Body"].read()
        except self.client.exceptions.NoSuchKey:
            raise NotFound(key) from None

    def holds(self, key: str, body: bytes) -> bool:
        from botocore.exceptions import ClientError

        try:
            head = self.client.head_object(Bucket=self.bucket, Key=key)
        except ClientError as e:
            if e.response["ResponseMetadata"]["HTTPStatusCode"] == 404:
                return False
            raise
        # With SSE-S3 the ETag of a single-part upload is the MD5 of the body.
        return head["ETag"].strip('"') == hashlib.md5(body, usedforsecurity=False).hexdigest()

    def put(
        self,
        key,
        body,
        content_type="application/octet-stream",
        content_encoding=None,
        cache_control=None,
    ) -> None:
        extra = {}
        if content_encoding:
            extra["ContentEncoding"] = content_encoding
        if cache_control:
            extra["CacheControl"] = cache_control
        self.client.put_object(
            Bucket=self.bucket, Key=key, Body=body, ContentType=content_type, **extra
        )

    def list(self, prefix: str) -> Iterator[str]:
        pages = self.client.get_paginator("list_objects_v2").paginate(
            Bucket=self.bucket, Prefix=prefix
        )
        for page in pages:
            for obj in page.get("Contents", []):
                yield obj["Key"]


def put_if_changed(store: Store, key: str, body: bytes, **headers) -> bool:
    """Write only when the content is new. Asking S3 costs a tenth of writing, and most of
    the several hundred site files are the same from one rollup to the next."""
    if store.holds(key, body):
        return False
    store.put(key, body, **headers)
    return True
