"""Object storage for product images (Q-019): MinIO locally, any S3 API later.

boto3 because it is the standard S3 client (SigV4, MinIO and R2 alike); its calls
are sync, so the api runs them in a thread. Tests override `get_storage`.
"""

import asyncio
import os
from collections.abc import Mapping
from typing import Protocol

import boto3
from botocore.exceptions import ClientError


class Storage(Protocol):
    async def get(self, key: str) -> bytes | None: ...
    async def put(self, key: str, data: bytes, content_type: str) -> None: ...


class S3Storage:
    def __init__(self, env: Mapping[str, str]) -> None:
        self._bucket = env["S3_BUCKET"]
        self._client = boto3.client(
            "s3",
            endpoint_url=env["S3_ENDPOINT"],
            aws_access_key_id=env["S3_ACCESS_KEY"],
            aws_secret_access_key=env["S3_SECRET_KEY"],
            region_name=env.get("S3_REGION", "us-east-1"),
        )

    async def get(self, key: str) -> bytes | None:
        def _get() -> bytes | None:
            try:
                body = self._client.get_object(Bucket=self._bucket, Key=key)["Body"]
            except ClientError as exc:
                if exc.response.get("Error", {}).get("Code") in {"NoSuchKey", "404"}:
                    return None
                raise
            return body.read()

        return await asyncio.to_thread(_get)

    async def put(self, key: str, data: bytes, content_type: str) -> None:
        await asyncio.to_thread(
            self._client.put_object,
            Bucket=self._bucket,
            Key=key,
            Body=data,
            ContentType=content_type,
        )


_storage: Storage | None = None


def get_storage() -> Storage:
    """The process-wide client from S3_* (FastAPI dependency)."""
    global _storage
    if _storage is None:
        _storage = S3Storage(os.environ)
    return _storage
