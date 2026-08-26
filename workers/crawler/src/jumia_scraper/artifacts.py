from __future__ import annotations

import gzip
import hashlib
import os
import re
import uuid
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Protocol, TypedDict, cast

import boto3
from botocore.exceptions import ClientError

SAFE_SOURCE = re.compile(r"^[a-z0-9_-]+$")


@dataclass(frozen=True, slots=True)
class StoredArtifact:
    storage_backend: str
    storage_key: str
    content_sha256: str
    uncompressed_size: int
    compressed_size: int
    created: bool


class ArtifactIntegrityError(RuntimeError):
    pass


class ArtifactStore(Protocol):
    def store(
        self,
        *,
        source: str,
        response_url: str,
        fetched_at: datetime,
        body: bytes,
        content_type: str,
    ) -> StoredArtifact: ...


class S3HeadResponse(TypedDict):
    ContentLength: int
    Metadata: dict[str, str]


class S3ArtifactClient(Protocol):
    def put_object(self, **kwargs: Any) -> object: ...

    def head_object(self, **kwargs: Any) -> S3HeadResponse: ...


def _compressed_artifact(
    *,
    source: str,
    response_url: str,
    fetched_at: datetime,
    body: bytes,
    content_type: str,
) -> tuple[str, str, bytes]:
    if not SAFE_SOURCE.fullmatch(source):
        raise ValueError("artifact source must contain only lowercase letters, digits, _ or -")

    url_sha256 = hashlib.sha256(response_url.encode()).hexdigest()
    content_sha256 = hashlib.sha256(body).hexdigest()
    extension = "html" if "html" in content_type.casefold() else "bin"
    storage_key = (
        f"{source}/{fetched_at:%Y/%m/%d}/{url_sha256[:2]}/{url_sha256}/"
        f"{content_sha256}.{extension}.gz"
    )
    return storage_key, content_sha256, gzip.compress(body, compresslevel=9, mtime=0)


class LocalGzipArtifactStore:
    """Filesystem-backed object store with content-addressed, compressed objects."""

    backend_name = "local_gzip"

    def __init__(self, root: Path) -> None:
        self.root = root.expanduser().resolve()

    def store(
        self,
        *,
        source: str,
        response_url: str,
        fetched_at: datetime,
        body: bytes,
        content_type: str,
    ) -> StoredArtifact:
        storage_key, content_sha256, compressed = _compressed_artifact(
            source=source,
            response_url=response_url,
            fetched_at=fetched_at,
            body=body,
            content_type=content_type,
        )
        destination = self.root / storage_key
        destination.parent.mkdir(parents=True, exist_ok=True)

        created = False
        if not destination.exists():
            temporary = destination.with_name(f".{destination.name}.{uuid.uuid4().hex}.tmp")
            try:
                with temporary.open("xb") as handle:
                    handle.write(compressed)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(temporary, destination)
                created = True
            finally:
                temporary.unlink(missing_ok=True)
        elif destination.read_bytes() != compressed:
            raise ArtifactIntegrityError(
                f"existing artifact does not match its content-addressed key: {storage_key}"
            )

        return StoredArtifact(
            storage_backend=self.backend_name,
            storage_key=storage_key,
            content_sha256=content_sha256,
            uncompressed_size=len(body),
            compressed_size=destination.stat().st_size,
            created=created,
        )


class S3GzipArtifactStore:
    """S3-compatible content-addressed artifact store for ephemeral cloud workers."""

    backend_name = "s3_gzip"

    def __init__(
        self,
        *,
        bucket: str,
        prefix: str = "artifacts",
        region_name: str = "",
        endpoint_url: str = "",
        client: S3ArtifactClient | None = None,
    ) -> None:
        if not bucket.strip():
            raise ValueError("artifact bucket must not be empty")
        cleaned_prefix = prefix.strip("/")
        if any(part in {"", ".", ".."} for part in cleaned_prefix.split("/")):
            raise ValueError("artifact prefix must contain safe, non-empty path segments")
        self.bucket = bucket
        self.prefix = cleaned_prefix
        self._client: S3ArtifactClient = client or cast(
            S3ArtifactClient,
            boto3.client(  # pyright: ignore[reportUnknownMemberType]
                "s3",
                region_name=region_name or None,
                endpoint_url=endpoint_url or None,
            ),
        )

    def store(
        self,
        *,
        source: str,
        response_url: str,
        fetched_at: datetime,
        body: bytes,
        content_type: str,
    ) -> StoredArtifact:
        relative_key, content_sha256, compressed = _compressed_artifact(
            source=source,
            response_url=response_url,
            fetched_at=fetched_at,
            body=body,
            content_type=content_type,
        )
        storage_key = f"{self.prefix}/{relative_key}"
        metadata = {
            "content-sha256": content_sha256,
            "uncompressed-size": str(len(body)),
            "original-content-type": content_type[:255],
        }
        created = False
        try:
            self._client.put_object(
                Bucket=self.bucket,
                Key=storage_key,
                Body=compressed,
                ContentType="application/gzip",
                Metadata=metadata,
                IfNoneMatch="*",
            )
            created = True
        except ClientError as error:
            error_response = cast(dict[str, Any], error.response)
            code = str(cast(dict[str, Any], error_response.get("Error", {})).get("Code", ""))
            status = cast(dict[str, Any], error_response.get("ResponseMetadata", {})).get(
                "HTTPStatusCode"
            )
            if code not in {"PreconditionFailed", "ConditionalRequestConflict"} and status not in {
                409,
                412,
            }:
                raise
            self._verify_existing(storage_key, content_sha256, len(compressed))

        return StoredArtifact(
            storage_backend=self.backend_name,
            storage_key=storage_key,
            content_sha256=content_sha256,
            uncompressed_size=len(body),
            compressed_size=len(compressed),
            created=created,
        )

    def _verify_existing(self, storage_key: str, content_sha256: str, size: int) -> None:
        existing = self._client.head_object(Bucket=self.bucket, Key=storage_key)
        metadata = existing.get("Metadata", {})
        if (
            metadata.get("content-sha256") != content_sha256
            or existing.get("ContentLength") != size
        ):
            raise ArtifactIntegrityError(
                f"existing artifact does not match its content-addressed key: {storage_key}"
            )
