from __future__ import annotations

import hashlib
import re
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urljoin, urlsplit, urlunsplit

from pydantic import HttpUrl
from selectolax.parser import HTMLParser

from jumia_scraper.discovery import is_jumia_product_url
from jumia_scraper.schemas import ParsedCategoryRankItem, ParsedCategoryRankPage

RANK_PARSER_VERSION = "jumia-category-visible-v1"
CATEGORY_SEGMENT = re.compile(r"^[a-z0-9][a-z0-9-]*$")
REVIEWED_CATEGORY_PATHS = {
    "/category-fashion-by-jumia/",
    "/electronics/",
    "/health-beauty/",
    "/home-office/",
    "/phones-tablets/",
}
DISALLOWED_CATEGORY_SEGMENTS = {
    "all-products",
    "assets",
    "brands",
    "cart",
    "catalog",
    "customer",
    "en",
    "flash-sales",
    "new-products",
    "recommendation",
    "seller",
    "special-price",
    "suggestion",
    "top-sellers",
    "wishlist",
}


class CategoryRankParseError(ValueError):
    pass


def is_jumia_category_url(url: str) -> bool:
    """Allow only clean, unfiltered first-page category URLs on the public Kenya origin."""
    try:
        parsed = urlsplit(url)
        port = parsed.port
    except ValueError:
        return False
    segments = [segment for segment in parsed.path.split("/") if segment]
    return bool(
        parsed.scheme == "https"
        and parsed.hostname == "www.jumia.co.ke"
        and parsed.netloc == "www.jumia.co.ke"
        and port is None
        and parsed.username is None
        and parsed.password is None
        and not parsed.query
        and not parsed.fragment
        and parsed.path.endswith("/")
        and parsed.path in REVIEWED_CATEGORY_PATHS
        and 1 <= len(segments) <= 2
        and "--" not in parsed.path
        and all(CATEGORY_SEGMENT.fullmatch(segment) for segment in segments)
        and not any(segment in DISALLOWED_CATEGORY_SEGMENTS for segment in segments)
    )


def parse_reviewed_category_seed(text: str) -> list[str]:
    entries = [
        (line_number, line.strip())
        for line_number, line in enumerate(text.splitlines(), start=1)
        if line.strip() and not line.lstrip().startswith("#")
    ]
    if not entries:
        raise ValueError("category URL file contains no crawl targets")
    invalid_lines = [line for line, url in entries if not is_jumia_category_url(url)]
    if invalid_lines:
        lines = ", ".join(str(line) for line in invalid_lines[:10])
        raise ValueError(f"invalid or disallowed category URL on line(s): {lines}")
    urls = [url for _, url in entries]
    duplicate_count = len(urls) - len(set(urls))
    if duplicate_count:
        raise ValueError(f"category URL file contains {duplicate_count} duplicate URL(s)")
    return urls


def load_reviewed_category_seed(path: Path) -> list[str]:
    return parse_reviewed_category_seed(path.read_text(encoding="utf-8"))


def _normalized_product_url(response_url: str, href: str) -> str:
    joined = urlsplit(urljoin(response_url, href))
    normalized = urlunsplit((joined.scheme, joined.netloc, joined.path, "", ""))
    if not is_jumia_product_url(normalized):
        raise CategoryRankParseError("category grid contains an invalid product URL")
    return normalized


def _required_equal_attribute(
    attributes: dict[str, str | None], first: str, second: str, *, label: str
) -> str:
    first_value = attributes.get(first)
    second_value = attributes.get(second)
    if not first_value or not second_value or first_value != second_value:
        raise CategoryRankParseError(f"category card has inconsistent {label} metadata")
    return first_value


def parse_jumia_category_rank(
    body: bytes | str,
    response_url: str,
    *,
    observed_at: datetime | None = None,
) -> ParsedCategoryRankPage:
    """Parse the visible, unsorted first-page category grid and nothing else."""
    if not is_jumia_category_url(response_url):
        raise CategoryRankParseError("rank parsing requires a clean first-page category URL")
    raw_body = body.encode() if isinstance(body, str) else body
    tree = HTMLParser(raw_body)
    sections = [section for section in tree.css("section.card.-fh") if section.css("article.prd")]
    if len(sections) != 1:
        raise CategoryRankParseError("expected exactly one visible category product grid")
    section = sections[0]
    heading = section.css_first("h1")
    category_name = heading.text(strip=True) if heading else ""
    if not category_name:
        raise CategoryRankParseError("category grid heading is missing")

    cards = section.css("article.prd")
    if not cards or len(cards) > 100:
        raise CategoryRankParseError("category grid item count is outside the safe range")
    items: list[ParsedCategoryRankItem] = []
    for dom_position, card in enumerate(cards, start=1):
        link = card.css_first("a.core[href]")
        if link is None:
            raise CategoryRankParseError("category card is missing its primary product link")
        attributes = link.attributes
        source_listing_id = _required_equal_attribute(
            attributes,
            "data-ga4-item_id",
            "data-gtm-id",
            label="listing identity",
        )
        position_value = _required_equal_attribute(
            attributes,
            "data-ga4-index",
            "data-gtm-position",
            label="position",
        )
        try:
            tracking_position = int(position_value)
        except ValueError as error:
            raise CategoryRankParseError("category card position is not an integer") from error
        if tracking_position != dom_position:
            raise CategoryRankParseError("tracking position does not match visible DOM position")
        href = attributes.get("href")
        if not href:
            raise CategoryRankParseError("category card product URL is missing")
        items.append(
            ParsedCategoryRankItem(
                source_listing_id=source_listing_id,
                canonical_url=HttpUrl(_normalized_product_url(response_url, href)),
                position_on_page=dom_position,
                tracking_position=tracking_position,
            )
        )

    category_key = urlsplit(response_url).path.strip("/")
    return ParsedCategoryRankPage(
        category_key=category_key,
        category_name=category_name,
        category_url=HttpUrl(response_url),
        observed_at=observed_at or datetime.now(UTC),
        response_sha256=hashlib.sha256(raw_body).hexdigest(),
        parser_version=RANK_PARSER_VERSION,
        items=items,
    )
