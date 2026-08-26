from __future__ import annotations

import gzip
from datetime import UTC, datetime
from pathlib import Path

import pytest
from jumia_scraper.artifacts import ArtifactIntegrityError, LocalGzipArtifactStore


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
