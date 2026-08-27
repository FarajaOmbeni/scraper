from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from jumia_scraper.parser import PARSER_VERSION, ProductParseError, parse_jumia_product

FIXTURES = Path(__file__).parent / "fixtures"


def test_parses_product_json_ld_into_normalized_observation() -> None:
    observed_at = datetime(2026, 8, 27, 6, 30, tzinfo=UTC)

    parsed = parse_jumia_product(
        (FIXTURES / "jumia_product.html").read_bytes(),
        "https://www.jumia.co.ke/redirected-product.html",
        observed_at=observed_at,
    )

    assert parsed.source == "jumia_ke"
    assert parsed.source_listing_id == "ACME-SPK-001"
    assert str(parsed.canonical_url) == ("https://www.jumia.co.ke/acme-wireless-speaker-12345.html")
    assert parsed.observed_at == observed_at
    assert parsed.title == "Acme Portable Wireless Speaker"
    assert parsed.brand == "Acme"
    assert parsed.category_path == ["Home", "Electronics", "Portable Audio"]
    assert parsed.currency == "KES"
    assert parsed.price_minor == 149_900
    assert parsed.rating == Decimal("4.3")
    assert parsed.review_count == 127
    assert parsed.stock_status == "instock"
    assert parsed.exposed_stock_quantity == 7
    assert parsed.parser_version == PARSER_VERSION
    assert parsed.extraction_confidence == Decimal("1.000")
    assert parsed.source_payload["extraction_sources"] == {
        "rating": "json_ld",
        "review_count": "json_ld",
    }
    assert len(parsed.response_sha256) == 64


def test_records_explicit_no_ratings_summary_as_zero() -> None:
    parsed = parse_jumia_product(
        (FIXTURES / "jumia_product_no_reviews.html").read_bytes(),
        "https://www.jumia.co.ke/product.html",
    )

    assert parsed.rating == Decimal("0")
    assert parsed.review_count == 0
    assert parsed.extraction_confidence == Decimal("1.000")
    assert parsed.source_payload["extraction_sources"] == {
        "rating": "visible_summary",
        "review_count": "visible_summary",
    }


def test_parses_visible_verified_rating_summary_when_json_ld_omits_it() -> None:
    html = (
        (FIXTURES / "jumia_product_no_reviews.html")
        .read_text()
        .replace("0 out of 5", "4.5 out of 5", 1)
        .replace("(No ratings available)", "(1,234 verified ratings)", 1)
    )

    parsed = parse_jumia_product(html, "https://www.jumia.co.ke/product.html")

    assert parsed.rating == Decimal("4.5")
    assert parsed.review_count == 1234


def test_does_not_treat_an_individual_review_star_as_product_rating() -> None:
    html = (
        (FIXTURES / "jumia_product_no_reviews.html")
        .read_text()
        .replace('<div class="rating-summary">', '<div class="rating-summary-removed">', 1)
        .replace('<div class="stars _m _al">', '<div class="summary-removed">', 1)
    )

    parsed = parse_jumia_product(html, "https://www.jumia.co.ke/product.html")

    assert parsed.rating is None
    assert parsed.review_count is None
    assert parsed.source_payload["extraction_sources"] == {
        "rating": None,
        "review_count": None,
    }


def test_preserves_explicit_zero_values_from_json_ld() -> None:
    html = (
        (FIXTURES / "jumia_product.html")
        .read_text()
        .replace('"ratingValue": "4.3"', '"ratingValue": 0')
        .replace('"reviewCount": "127"', '"reviewCount": 0')
    )

    parsed = parse_jumia_product(html, "https://www.jumia.co.ke/product.html")

    assert parsed.rating == Decimal("0")
    assert parsed.review_count == 0
    assert parsed.source_payload["extraction_sources"] == {
        "rating": "json_ld",
        "review_count": "json_ld",
    }


def test_does_not_invent_stock_quantity_from_prose() -> None:
    html = (
        (FIXTURES / "jumia_product.html")
        .read_text()
        .replace(
            '"inventoryLevel": {"@type": "QuantitativeValue", "value": 7}',
            '"seller": {"@type": "Organization", "name": "Fixture Seller"}',
        )
    )

    parsed = parse_jumia_product(html, "https://www.jumia.co.ke/product.html")

    assert parsed.exposed_stock_quantity is None


def test_requires_product_structured_data() -> None:
    with pytest.raises(ProductParseError, match="no Product JSON-LD"):
        parse_jumia_product("<html><body>Not a product</body></html>", "https://example.test")


def test_requires_stable_listing_identity() -> None:
    html = (
        (FIXTURES / "jumia_product.html")
        .read_text()
        .replace(
            '"sku": "ACME-SPK-001",',
            "",
        )
    )

    with pytest.raises(ProductParseError, match="stable listing identity"):
        parse_jumia_product(html, "https://www.jumia.co.ke/product.html")


def test_skips_malformed_json_ld_before_valid_product() -> None:
    html = (
        (FIXTURES / "jumia_product.html")
        .read_text()
        .replace(
            '<script type="application/ld+json">',
            '<script type="application/ld+json">{not-json}</script>'
            '<script type="application/ld+json">',
            1,
        )
    )

    parsed = parse_jumia_product(html, "https://www.jumia.co.ke/product.html")

    assert parsed.source_listing_id == "ACME-SPK-001"
