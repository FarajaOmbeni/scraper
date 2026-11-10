from datetime import UTC, datetime
from pathlib import Path

import pytest
from jumia_scraper.rankings import (
    CategoryRankParseError,
    is_jumia_category_url,
    parse_jumia_category_rank,
    parse_reviewed_category_seed,
)

FIXTURE = Path(__file__).parent / "fixtures" / "jumia_category.html"
CATEGORY_URL = "https://www.jumia.co.ke/phones-tablets/"


@pytest.mark.parametrize(
    "url",
    [
        CATEGORY_URL,
        "https://www.jumia.co.ke/category-fashion-by-jumia/",
        "https://www.jumia.co.ke/electronics/",
        "https://www.jumia.co.ke/health-beauty/",
        "https://www.jumia.co.ke/home-office/",
    ],
)
def test_category_url_policy_accepts_only_clean_category_shapes(url: str) -> None:
    assert is_jumia_category_url(url)


@pytest.mark.parametrize(
    "url",
    [
        "http://www.jumia.co.ke/phones-tablets/",
        "https://jumia.co.ke/phones-tablets/",
        "https://www.jumia.co.ke/phones-tablets",
        "https://www.jumia.co.ke/phones-tablets/?page=1",
        "https://www.jumia.co.ke/phones-tablets/?page=4",
        "https://www.jumia.co.ke/phones-tablets/?page=2&sort=rating",
        "https://www.jumia.co.ke/phones-tablets/?sort=rating",
        "https://www.jumia.co.ke/phones-tablets/?page=2#catalog-listing",
        "https://www.jumia.co.ke/catalog/?q=phone",
        "https://www.jumia.co.ke/top-sellers/",
        "https://www.jumia.co.ke/seller/example/",
        "https://www.jumia.co.ke/phones-tablets/smartphones/",
        "https://www.jumia.co.ke/unreviewed-category/",
        "https://www.jumia.co.ke/fixture-phone-1001.html",
    ],
)
def test_category_url_policy_rejects_non_reviewed_surfaces(url: str) -> None:
    assert not is_jumia_category_url(url)


def test_category_seed_rejects_duplicates_and_disallowed_routes() -> None:
    with pytest.raises(ValueError, match="duplicate"):
        parse_reviewed_category_seed(f"{CATEGORY_URL}\n{CATEGORY_URL}\n")
    with pytest.raises(ValueError, match=r"line\(s\): 2"):
        parse_reviewed_category_seed("# reviewed\nhttps://www.jumia.co.ke/catalog/?q=phone\n")


def test_parser_extracts_only_visible_main_grid_positions() -> None:
    observed_at = datetime(2026, 8, 28, 9, 0, tzinfo=UTC)

    parsed = parse_jumia_category_rank(
        FIXTURE.read_bytes(),
        CATEGORY_URL,
        observed_at=observed_at,
    )

    assert parsed.category_key == "phones-tablets"
    assert parsed.category_name == "Phones & Tablets"
    assert parsed.rank_type == "visible_category_position"
    assert parsed.page_number == 1
    assert parsed.observed_at == observed_at
    assert len(parsed.response_sha256) == 64
    assert [item.source_listing_id for item in parsed.items] == [
        "PHONE-001",
        "PHONE-002",
        "PHONE-003",
    ]
    assert [item.position_on_page for item in parsed.items] == [1, 2, 3]
    assert [str(item.canonical_url) for item in parsed.items] == [
        "https://www.jumia.co.ke/fixture-phone-1001.html",
        "https://www.jumia.co.ke/fixture-phone-1002.html",
        "https://www.jumia.co.ke/fixture-phone-1003.html",
    ]


@pytest.mark.parametrize(
    ("before", "after", "message"),
    [
        ('data-gtm-id="PHONE-001"', 'data-gtm-id="OTHER"', "identity"),
        ('data-gtm-position="2"', 'data-gtm-position="7"', "position"),
        ('data-ga4-index="3"', 'data-ga4-index="2"', "position"),
        ('href="/fixture-phone-1001.html"', 'href="/catalog/?q=phone"', "product URL"),
    ],
)
def test_parser_fails_closed_on_ambiguous_grid_metadata(
    before: str,
    after: str,
    message: str,
) -> None:
    body = FIXTURE.read_text().replace(before, after, 1)

    with pytest.raises(CategoryRankParseError, match=message):
        parse_jumia_category_rank(body, CATEGORY_URL)


def test_parser_rejects_more_than_one_main_grid() -> None:
    grid = FIXTURE.read_text()
    second_grid = grid.replace("Phones &amp; Tablets", "Other", 1)

    with pytest.raises(CategoryRankParseError, match="exactly one"):
        parse_jumia_category_rank(grid + second_grid, CATEGORY_URL)
