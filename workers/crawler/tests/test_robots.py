from __future__ import annotations

from pathlib import Path

from jumia_scraper.robots import RobotsPolicy

FIXTURES = Path(__file__).parent / "fixtures"


def test_policy_allows_reviewed_category_and_denies_search_and_seller_paths() -> None:
    policy = RobotsPolicy(
        "https://www.jumia.co.ke/robots.txt",
        (FIXTURES / "robots.txt").read_text(),
        "JumiaResearchBot/0.1 (+mailto:crawl@example.test)",
    )

    assert policy.can_fetch("https://www.jumia.co.ke/category/phones")
    assert not policy.can_fetch("https://www.jumia.co.ke/catalog/?q=phone")
    assert not policy.can_fetch("https://www.jumia.co.ke/example/seller/acme")
    assert not policy.can_fetch("https://www.jumia.co.ke/example/top-sellers/")


def test_policy_fails_closed_for_a_different_origin() -> None:
    policy = RobotsPolicy(
        "https://www.jumia.co.ke/robots.txt",
        (FIXTURES / "robots.txt").read_text(),
        "JumiaResearchBot/0.1 (+mailto:crawl@example.test)",
    )

    assert not policy.can_fetch("https://vendor.jumia.co.ke/category/phones")
