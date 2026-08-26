from __future__ import annotations

import os
import uuid
from pathlib import Path
from typing import Any, Protocol, TypedDict, cast
from urllib.parse import unquote, urlparse

import boto3

from jumia_scraper.discovery import is_jumia_product_url

MAX_SEED_BYTES = 1_000_000


class SeedBody(Protocol):
    def read(self, amount: int = -1, /) -> bytes: ...


class S3SeedResponse(TypedDict):
    ContentLength: int
    Body: SeedBody


class S3SeedClient(Protocol):
    def get_object(self, **kwargs: Any) -> S3SeedResponse: ...


def parse_reviewed_seed(text: str) -> list[str]:
    entries = [
        (line_number, line.strip())
        for line_number, line in enumerate(text.splitlines(), start=1)
        if line.strip() and not line.lstrip().startswith("#")
    ]
    if not entries:
        raise ValueError("URL file contains no crawl targets")

    invalid_lines = [line_number for line_number, url in entries if not is_jumia_product_url(url)]
    if invalid_lines:
        lines = ", ".join(str(line_number) for line_number in invalid_lines[:10])
        raise ValueError(f"invalid or disallowed product URL on line(s): {lines}")

    urls = [url for _, url in entries]
    duplicate_count = len(urls) - len(set(urls))
    if duplicate_count:
        raise ValueError(f"URL file contains {duplicate_count} duplicate URL(s)")
    return urls


def load_reviewed_seed(path: Path) -> list[str]:
    return parse_reviewed_seed(path.read_text(encoding="utf-8"))


def materialize_reviewed_seed(
    seed_uri: str,
    destination: Path,
    *,
    region_name: str = "",
    endpoint_url: str = "",
    s3_client: S3SeedClient | None = None,
) -> int:
    """Download a bounded seed object atomically and validate it before a crawl."""
    parsed = urlparse(seed_uri)
    if parsed.scheme == "s3":
        if not parsed.netloc or not parsed.path.lstrip("/") or parsed.query or parsed.fragment:
            raise ValueError("seed URI must be in the form s3://bucket/key")
        client: S3SeedClient = s3_client or cast(
            S3SeedClient,
            boto3.client(  # pyright: ignore[reportUnknownMemberType]
                "s3",
                region_name=region_name or None,
                endpoint_url=endpoint_url or None,
            ),
        )
        response = client.get_object(Bucket=parsed.netloc, Key=unquote(parsed.path.lstrip("/")))
        declared_size = response.get("ContentLength")
        if declared_size > MAX_SEED_BYTES:
            raise ValueError(f"seed object exceeds the {MAX_SEED_BYTES}-byte safety limit")
        body = response["Body"].read(MAX_SEED_BYTES + 1)
    elif parsed.scheme in {"", "file"}:
        source = Path(unquote(parsed.path) if parsed.scheme == "file" else seed_uri).expanduser()
        if not source.is_file():
            raise ValueError(f"seed file does not exist: {source}")
        if source.stat().st_size > MAX_SEED_BYTES:
            raise ValueError(f"seed file exceeds the {MAX_SEED_BYTES}-byte safety limit")
        body = source.read_bytes()
    else:
        raise ValueError("seed URI must use s3://, file://, or a local path")

    if len(body) > MAX_SEED_BYTES:
        raise ValueError(f"seed content exceeds the {MAX_SEED_BYTES}-byte safety limit")
    try:
        text = body.decode("utf-8")
    except UnicodeDecodeError as error:
        raise ValueError("seed content must be UTF-8 text") from error
    urls = parse_reviewed_seed(text)

    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(f".{destination.name}.{uuid.uuid4().hex}.tmp")
    try:
        with temporary.open("x", encoding="utf-8") as handle:
            handle.write("\n".join(urls))
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)
    return len(urls)
