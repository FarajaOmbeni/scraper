from __future__ import annotations

import hashlib
import re
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import TypedDict
from urllib.parse import urljoin, urlsplit, urlunsplit

from pydantic import HttpUrl
from selectolax.parser import HTMLParser, Node

from jumia_scraper.discovery import is_jumia_product_url
from jumia_scraper.schemas import ParsedCategoryRankItem, ParsedCategoryRankPage

RANK_PARSER_VERSION = "jumia-category-visible-v2"
CATEGORY_SEGMENT = re.compile(r"^[a-z0-9][a-z0-9-]*$")
# Jumia lists 40 products per category page. A later page is requested only after a full page, so
# the absolute position of a card is (page - 1) * CATEGORY_PAGE_SIZE + position on the page.
CATEGORY_PAGE_SIZE = 40
MAX_CATEGORY_PAGES = 3
PAGE_QUERY = re.compile(r"^page=([2-9])$")

# Every collected surface maps to one of the five research markets used by onboarding and scoring.
# The map is the request boundary: a URL whose path is not a key here is never fetched.
REVIEWED_CATEGORY_MARKETS: dict[str, str] = {
    # Market family pages (reviewed 2026-08-28).
    "home-office": "home-office",
    "phones-tablets": "phones-tablets",
    "electronics": "electronics",
    "health-beauty": "health-beauty",
    "category-fashion-by-jumia": "category-fashion-by-jumia",
    # home-office subcategories (reviewed 2026-11-10).
    "kitchen-dinning-small-appliances": "home-office",
    "kitchen-dining-cookware": "home-office",
    "kitchen-utensils-gadgets": "home-office",
    "kitchen-storage-organization": "home-office",
    "kitchen-dining-bakeware": "home-office",
    "coffee-tea-espresso": "home-office",
    "travel-to-go-drinkware": "home-office",
    "dining-entertaining": "home-office",
    "home-cooking-appliances-cookers": "home-office",
    "cooking-appliances-cook-top": "home-office",
    "water-dispensers-coolers": "home-office",
    "irons": "home-office",
    "garment-steamers": "home-office",
    "household-fans": "home-office",
    "home-kitchen-storage-organization": "home-office",
    "bedding": "home-office",
    "bath": "home-office",
    "home-decor": "home-office",
    "lighting-ceiling-fans": "home-office",
    "home-office-appliances": "home-office",
    "home-kitchen": "home-office",
    # phones-tablets subcategories (reviewed 2026-11-10).
    "smartphones": "phones-tablets",
    "cell-phones": "phones-tablets",
    "mobile-phone-bluetooth-headsets": "phones-tablets",
    "mobile-phone-battery-chargers": "phones-tablets",
    "phones-battery-packs": "phones-tablets",
    "mobile-phone-accessories-cables": "phones-tablets",
    "mobile-phone-cases-covers": "phones-tablets",
    "mobile-phone-screen-protectors": "phones-tablets",
    "smart-watches": "phones-tablets",
    "mobile-phone-portable-audio-speakers-docks": "phones-tablets",
    "mobile-phones-car-accessories": "phones-tablets",
    "phone-stands": "phones-tablets",
    "smartphone-tripod": "phones-tablets",
    "mobile-flashes-selfie-lights": "phones-tablets",
    "tablets-accessories": "phones-tablets",
    "mobile-accessories": "phones-tablets",
    # electronics subcategories (reviewed 2026-11-10).
    "televisions": "electronics",
    "digital-terrestrial-receivers": "electronics",
    "electronic-portable-audio": "electronics",
    "mini-shelf-system": "electronics",
    "electronics-audio": "electronics",
    "electronics-earbud-headphones": "electronics",
    "electronics-over-ear-headphones": "electronics",
    "security-surveillance": "electronics",
    "car-vehicle-electonics": "electronics",
    "electronic-accessories-supplies": "electronics",
    "cameras": "electronics",
    # health-beauty subcategories (reviewed 2026-11-10).
    "skin-care-prducts": "health-beauty",
    "styling-products-deodorant-antiperspirants": "health-beauty",
    "styling-products-shave-hair-removal": "health-beauty",
    "hair-care-styling-tools-appliances-d": "health-beauty",
    "hair-styling-styling-products-d": "health-beauty",
    "extension-wigs-acessories-d": "health-beauty",
    "womens-face-make-up": "health-beauty",
    "lips-make-up": "health-beauty",
    "mens-fragrances": "health-beauty",
    "womens-fragrances": "health-beauty",
    "oral-care": "health-beauty",
    # category-fashion-by-jumia subcategories (reviewed 2026-11-10).
    "men-sneakers": "category-fashion-by-jumia",
    "men-slippers-sandals": "category-fashion-by-jumia",
    "mens-underwear": "category-fashion-by-jumia",
    "mens-shirts": "category-fashion-by-jumia",
    "mens-pants": "category-fashion-by-jumia",
    "womens-sneakers": "category-fashion-by-jumia",
    "womens-sandals-slippers": "category-fashion-by-jumia",
    "womens-dresses": "category-fashion-by-jumia",
    "womens-tops-tees": "category-fashion-by-jumia",
    "womens-shoulder-bags": "category-fashion-by-jumia",
    "mens-watches": "category-fashion-by-jumia",
    "women-watches": "category-fashion-by-jumia",
    "luggage-travel-gear": "category-fashion-by-jumia",
}

MARKET_NAMES: dict[str, str] = {
    "category-fashion-by-jumia": "Fashion Products",
    "electronics": "Electronics Store",
    "health-beauty": "Health & Beauty",
    "home-office": "Home & Kitchen Products",
    "phones-tablets": "Phones & Tablets",
}
REVIEWED_CATEGORY_PATHS = {f"/{slug}/" for slug in REVIEWED_CATEGORY_MARKETS}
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


def category_page_number(url: str) -> int | None:
    """Return the page of a reviewed category URL, or None when the URL is outside the boundary."""
    try:
        parsed = urlsplit(url)
        port = parsed.port
    except ValueError:
        return None
    if parsed.query:
        match = PAGE_QUERY.fullmatch(parsed.query)
        if match is None or int(match.group(1)) > MAX_CATEGORY_PAGES:
            return None
        page_number = int(match.group(1))
    else:
        page_number = 1
    segments = [segment for segment in parsed.path.split("/") if segment]
    allowed = bool(
        parsed.scheme == "https"
        and parsed.hostname == "www.jumia.co.ke"
        and parsed.netloc == "www.jumia.co.ke"
        and port is None
        and parsed.username is None
        and parsed.password is None
        and not parsed.fragment
        and parsed.path.endswith("/")
        and parsed.path in REVIEWED_CATEGORY_PATHS
        and len(segments) == 1
        and "--" not in parsed.path
        and all(CATEGORY_SEGMENT.fullmatch(segment) for segment in segments)
        and not any(segment in DISALLOWED_CATEGORY_SEGMENTS for segment in segments)
    )
    return page_number if allowed else None


def is_jumia_category_url(url: str) -> bool:
    """Allow only reviewed category paths, unsorted and unfiltered, on pages 1..MAX pages."""
    return category_page_number(url) is not None


def is_category_seed_url(url: str) -> bool:
    """Seeds are always the clean first page; later pages are derived by the crawler."""
    return category_page_number(url) == 1


def category_page_url(seed_url: str, page_number: int) -> str:
    if not is_category_seed_url(seed_url) or not 1 <= page_number <= MAX_CATEGORY_PAGES:
        raise ValueError("page URLs can only be derived from a reviewed seed within the page cap")
    return seed_url if page_number == 1 else f"{seed_url}?page={page_number}"


def market_key_for_surface(category_key: str) -> str | None:
    """Map a collected category surface to its research market, if it is a reviewed surface."""
    return REVIEWED_CATEGORY_MARKETS.get(category_key)


def parse_reviewed_category_seed(text: str) -> list[str]:
    entries = [
        (line_number, line.strip())
        for line_number, line in enumerate(text.splitlines(), start=1)
        if line.strip() and not line.lstrip().startswith("#")
    ]
    if not entries:
        raise ValueError("category URL file contains no crawl targets")
    invalid_lines = [line for line, url in entries if not is_category_seed_url(url)]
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


_AMOUNT = re.compile(r"KSh\s*([\d,]+(?:\.\d{1,2})?)")
_DISCOUNT = re.compile(r"^-?(\d{1,2})%$")
_REVIEW_COUNT = re.compile(r"\((\d[\d,]*)\)")


def _first_amount_minor(text: str | None) -> int | None:
    """Parse the first KSh amount on a card; a price range uses its low end."""
    if not text:
        return None
    match = _AMOUNT.search(text)
    if match is None:
        return None
    value = Decimal(match.group(1).replace(",", ""))
    minor = int((value * 100).to_integral_value())
    return minor if minor > 0 else None


def _card_text(card: Node, selector: str) -> str | None:
    node = card.css_first(selector)
    if node is None:
        return None
    text = node.text(strip=True, separator=" ")
    return text or None


class CardDetails(TypedDict):
    title: str | None
    brand: str | None
    price_minor: int | None
    previous_price_minor: int | None
    discount_percent: int | None
    rating: Decimal | None
    review_count: int | None
    is_official_store: bool
    low_stock: bool
    has_multiple_offers: bool
    tags: str | None


def _card_details(card: Node, attributes: dict[str, str | None]) -> CardDetails:
    """Optional, display-level card signals. Missing values stay None; they are never zeroed."""
    discount_text = _card_text(card, ".bdg._dsct")
    discount_match = _DISCOUNT.fullmatch(discount_text or "")
    rating_text = _card_text(card, "span.rv-avg")
    try:
        rating = Decimal(rating_text) if rating_text else None
    except ArithmeticError:
        rating = None
    if rating is not None and not Decimal(0) <= rating <= Decimal(5):
        rating = None
    count_match = _REVIEW_COUNT.search(_card_text(card, "span.rv-cnt") or "")
    banner = (_card_text(card, ".rot-bnr") or "").casefold()
    offers = (_card_text(card, ".mpg") or "").casefold()
    tags = (attributes.get("data-ga4-tags") or "").strip()
    brand = (attributes.get("data-ga4-item_brand") or "").strip()
    title = _card_text(card, "h3.name")
    return {
        "title": title[:500] if title else None,
        "brand": brand[:255] or None,
        "price_minor": _first_amount_minor(_card_text(card, "div.prc")),
        "previous_price_minor": _first_amount_minor(_card_text(card, "div.old")),
        "discount_percent": int(discount_match.group(1)) if discount_match else None,
        "rating": rating,
        "review_count": int(count_match.group(1).replace(",", "")) if count_match else None,
        "is_official_store": card.css_first(".bdg._ofcl") is not None,
        "low_stock": "low stock" in banner,
        "has_multiple_offers": "offers from" in offers,
        "tags": tags[:500] or None,
    }


def parse_jumia_category_rank(
    body: bytes | str,
    response_url: str,
    *,
    observed_at: datetime | None = None,
) -> ParsedCategoryRankPage:
    """Parse the visible category grid in Jumia's default (Popularity) order and nothing else."""
    page_number = category_page_number(response_url)
    if page_number is None:
        raise CategoryRankParseError("rank parsing requires a reviewed, unsorted category URL")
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
                absolute_position=(page_number - 1) * CATEGORY_PAGE_SIZE + dom_position,
                **_card_details(card, attributes),
            )
        )

    category_key = urlsplit(response_url).path.strip("/")
    market_key = market_key_for_surface(category_key)
    if market_key is None:
        raise CategoryRankParseError("category surface is not mapped to a research market")
    return ParsedCategoryRankPage(
        category_key=category_key,
        category_name=category_name,
        category_url=HttpUrl(response_url),
        market_key=market_key,
        page_number=page_number,
        observed_at=observed_at or datetime.now(UTC),
        response_sha256=hashlib.sha256(raw_body).hexdigest(),
        parser_version=RANK_PARSER_VERSION,
        items=items,
    )
