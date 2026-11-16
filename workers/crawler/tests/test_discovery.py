from __future__ import annotations

import gzip
from pathlib import Path

import pytest
from jumia_scraper.discovery import (
    SitemapParseError,
    is_jumia_product_url,
    is_product_sitemap_url,
    parse_product_sitemap,
    parse_sitemap_index,
)

FIXTURES = Path(__file__).parent / "fixtures"


def test_sitemap_index_selects_only_naturally_ordered_product_shards() -> None:
    selected = parse_sitemap_index(
        (FIXTURES / "sitemap_index.xml").read_bytes(),
        max_decompressed_bytes=100_000,
        shard_offset=1,
        max_sitemaps=2,
    )

    assert selected == [
        "https://static.jumia.co.ke/products-sitemap-2.xml.gz",
        "https://static.jumia.co.ke/products-sitemap-10.xml.gz",
    ]


@pytest.mark.parametrize(
    ("offset", "expected"),
    [
        # The cursor reaching the end wraps to the first shard instead of failing the run.
        (3, ["products-sitemap", "products-sitemap-2"]),
        # A selection crossing the end continues from the first shard.
        (2, ["products-sitemap-10", "products-sitemap"]),
        # Production on 2026-11-14: cursor 90 with fewer shards than before.
        (90, ["products-sitemap", "products-sitemap-2"]),
    ],
)
def test_sitemap_index_cursor_wraps_past_the_last_shard(offset: int, expected: list[str]) -> None:
    selected = parse_sitemap_index(
        (FIXTURES / "sitemap_index.xml").read_bytes(),
        max_decompressed_bytes=100_000,
        shard_offset=offset,
        max_sitemaps=2,
    )

    assert [url.rsplit("/", 1)[-1].removesuffix(".xml.gz") for url in selected] == expected


def test_sitemap_index_never_selects_a_shard_twice_in_one_run() -> None:
    selected = parse_sitemap_index(
        (FIXTURES / "sitemap_index.xml").read_bytes(),
        max_decompressed_bytes=100_000,
        shard_offset=1,
        max_sitemaps=10,
    )

    assert len(selected) == len(set(selected)) == 3


def test_product_sitemap_decompresses_and_ignores_images_and_disallowed_urls() -> None:
    compressed = gzip.compress((FIXTURES / "product_sitemap.xml").read_bytes(), mtime=0)

    discovered = parse_product_sitemap(
        compressed,
        max_decompressed_bytes=100_000,
        max_urls=10,
    )

    assert discovered == [
        "https://www.jumia.co.ke/acme-speaker-1001.html",
        "https://www.jumia.co.ke/lesia-phone-mpg1002.html",
    ]


def test_product_sitemap_honors_url_and_decompression_limits() -> None:
    body = gzip.compress((FIXTURES / "product_sitemap.xml").read_bytes(), mtime=0)

    assert len(parse_product_sitemap(body, max_decompressed_bytes=100_000, max_urls=1)) == 1
    with pytest.raises(SitemapParseError, match="decompressed size limit"):
        parse_product_sitemap(body, max_decompressed_bytes=100, max_urls=10)


def test_sitemap_parser_rejects_entities_and_wrong_document_type() -> None:
    malicious = (
        b" " * 5_000 + b'<!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]><urlset />'
    )

    with pytest.raises(SitemapParseError, match="DTD and entity"):
        parse_product_sitemap(malicious, max_decompressed_bytes=10_000, max_urls=1)
    with pytest.raises(SitemapParseError, match="expected a sitemap index"):
        parse_sitemap_index(
            b"<urlset />",
            max_decompressed_bytes=10_000,
            shard_offset=0,
            max_sitemaps=1,
        )


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://www.jumia.co.ke/valid-product-123.html", True),
        ("https://www.jumia.co.ke/valid-product-mpg123.html", True),
        ("http://www.jumia.co.ke/valid-product-123.html", False),
        ("https://www.jumia.co.ke/valid-product-123.html?q=x", False),
        ("https://www.jumia.co.ke/product--variant-123.html", False),
        ("https://www.jumia.co.ke/product-%2D%2D-123.html", False),
        ("https://www.jumia.co.ke:443/valid-product-123.html", False),
        ("https://www.jumia.co.ke/nested/product-123.html", False),
        ("https://example.test/valid-product-123.html", False),
    ],
)
def test_product_url_policy(url: str, expected: bool) -> None:
    assert is_jumia_product_url(url) is expected


def test_product_sitemap_url_policy() -> None:
    assert is_product_sitemap_url("https://static.jumia.co.ke/products-sitemap-107.xml.gz")
    assert not is_product_sitemap_url("https://static.jumia.co.ke/brands-sitemap.xml.gz")
    assert not is_product_sitemap_url(
        "https://static.jumia.co.ke/products-sitemap-1.xml.gz?unexpected=1"
    )
