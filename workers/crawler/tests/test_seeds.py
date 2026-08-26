from __future__ import annotations

from io import BytesIO
from pathlib import Path
from typing import Any

import pytest
from jumia_scraper.seeds import S3SeedResponse, materialize_reviewed_seed, parse_reviewed_seed

VALID_URL = "https://www.jumia.co.ke/fixture-product-123.html"


class FakeSeedClient:
    def __init__(self, body: bytes) -> None:
        self.body = body
        self.request: dict[str, str] = {}

    def get_object(self, **kwargs: Any) -> S3SeedResponse:
        self.request = kwargs
        return {"ContentLength": len(self.body), "Body": BytesIO(self.body)}


def test_parse_reviewed_seed_filters_comments_and_rejects_duplicates() -> None:
    assert parse_reviewed_seed(f"# approved\n{VALID_URL}\n") == [VALID_URL]

    with pytest.raises(ValueError, match="duplicate"):
        parse_reviewed_seed(f"{VALID_URL}\n{VALID_URL}\n")


def test_materialize_local_seed_normalizes_valid_urls(tmp_path: Path) -> None:
    source = tmp_path / "source.txt"
    destination = tmp_path / "runtime" / "seed.txt"
    source.write_text(f"# reviewed manually\n  {VALID_URL}  \n")

    count = materialize_reviewed_seed(str(source), destination)

    assert count == 1
    assert destination.read_text() == f"{VALID_URL}\n"


def test_materialize_s3_seed_uses_expected_bucket_and_key(tmp_path: Path) -> None:
    client = FakeSeedClient(f"{VALID_URL}\n".encode())
    destination = tmp_path / "seed.txt"

    count = materialize_reviewed_seed(
        "s3://crawler-data/seeds/reviewed%20urls.txt",
        destination,
        s3_client=client,
    )

    assert count == 1
    assert client.request == {"Bucket": "crawler-data", "Key": "seeds/reviewed urls.txt"}


def test_materialize_seed_rejects_invalid_scheme(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="must use s3"):
        materialize_reviewed_seed("https://example.test/seed.txt", tmp_path / "seed.txt")
