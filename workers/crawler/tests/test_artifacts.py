from __future__ import annotations

import gzip
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from botocore.exceptions import ClientError
from jumia_scraper.artifacts import (
    ArtifactIntegrityError,
    LocalGzipArtifactStore,
    S3GzipArtifactStore,
    S3HeadResponse,
)


class FakeS3ArtifactClient:
    def __init__(self) -> None:
        self.objects: dict[str, tuple[bytes, dict[str, str]]] = {}

    def put_object(self, **kwargs: Any) -> object:
        key = str(kwargs["Key"])
        if key in self.objects:
            error_response: Any = {
                "Error": {"Code": "PreconditionFailed"},
                "ResponseMetadata": {"HTTPStatusCode": 412},
            }
            raise ClientError(
                error_response,
                "PutObject",
            )
        self.objects[key] = (kwargs["Body"], kwargs["Metadata"])
        return {}

    def head_object(self, **kwargs: Any) -> S3HeadResponse:
        body, metadata = self.objects[str(kwargs["Key"])]
        return {"ContentLength": len(body), "Metadata": metadata}


def test_local_artifact_store_compresses_and_deduplicates(tmp_path: Path) -> None:
    store = LocalGzipArtifactStore(tmp_path)
    body = b"<html><body>repeatable evidence</body></html>" * 100

    first = store.store(
        source="jumia_ke",
        response_url="https://www.jumia.co.ke/product.html?ignored=secret",
        fetched_at=datetime(2026, 8, 27, 10, 0, tzinfo=UTC),
        body=body,
        content_type="text/html; charset=utf-8",
    )
    second = store.store(
        source="jumia_ke",
        response_url="https://www.jumia.co.ke/product.html?ignored=secret",
        fetched_at=datetime(2026, 8, 27, 10, 0, tzinfo=UTC),
        body=body,
        content_type="text/html; charset=utf-8",
    )

    artifact_path = tmp_path / first.storage_key
    assert first.created is True
    assert second.created is False
    assert first.storage_key == second.storage_key
    assert "secret" not in first.storage_key
    assert artifact_path.suffix == ".gz"
    assert first.compressed_size < first.uncompressed_size
    assert gzip.decompress(artifact_path.read_bytes()) == body


def test_local_artifact_store_rejects_unsafe_source(tmp_path: Path) -> None:
    store = LocalGzipArtifactStore(tmp_path)

    with pytest.raises(ValueError, match="artifact source"):
        store.store(
            source="../../escape",
            response_url="https://example.test/product",
            fetched_at=datetime(2026, 8, 27, 10, 0, tzinfo=UTC),
            body=b"content",
            content_type="text/html",
        )


def test_local_artifact_store_detects_corrupted_existing_object(tmp_path: Path) -> None:
    store = LocalGzipArtifactStore(tmp_path)
    stored = store.store(
        source="jumia_ke",
        response_url="https://www.jumia.co.ke/product.html",
        fetched_at=datetime(2026, 8, 27, 10, 0, tzinfo=UTC),
        body=b"expected response",
        content_type="text/html",
    )
    (tmp_path / stored.storage_key).write_bytes(b"corrupt")

    with pytest.raises(ArtifactIntegrityError, match="content-addressed key"):
        store.store(
            source="jumia_ke",
            response_url="https://www.jumia.co.ke/product.html",
            fetched_at=datetime(2026, 8, 27, 10, 0, tzinfo=UTC),
            body=b"expected response",
            content_type="text/html",
        )


def test_s3_artifact_store_writes_and_deduplicates() -> None:
    client = FakeS3ArtifactClient()
    store = S3GzipArtifactStore(bucket="evidence", prefix="raw/v1", client=client)
    arguments = {
        "source": "jumia_ke",
        "response_url": "https://www.jumia.co.ke/product.html",
        "fetched_at": datetime(2026, 8, 27, 10, 0, tzinfo=UTC),
        "body": b"<html>cloud evidence</html>",
        "content_type": "text/html",
    }

    first = store.store(**arguments)  # type: ignore[arg-type]
    second = store.store(**arguments)  # type: ignore[arg-type]

    assert first.created is True
    assert second.created is False
    assert first.storage_backend == "s3_gzip"
    assert first.storage_key.startswith("raw/v1/jumia_ke/2026/08/27/")
    compressed, metadata = client.objects[first.storage_key]
    assert gzip.decompress(compressed) == arguments["body"]
    assert metadata["content-sha256"] == first.content_sha256


def test_s3_artifact_store_detects_conflicting_existing_object() -> None:
    client = FakeS3ArtifactClient()
    store = S3GzipArtifactStore(bucket="evidence", client=client)
    arguments = {
        "source": "jumia_ke",
        "response_url": "https://www.jumia.co.ke/product.html",
        "fetched_at": datetime(2026, 8, 27, 10, 0, tzinfo=UTC),
        "body": b"expected",
        "content_type": "text/html",
    }
    first = store.store(**arguments)  # type: ignore[arg-type]
    compressed, metadata = client.objects[first.storage_key]
    client.objects[first.storage_key] = (compressed + b"corrupt", metadata)

    with pytest.raises(ArtifactIntegrityError, match="content-addressed key"):
        store.store(**arguments)  # type: ignore[arg-type]
