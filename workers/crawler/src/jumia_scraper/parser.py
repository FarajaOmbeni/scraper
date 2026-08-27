from __future__ import annotations

import hashlib
import json
import re
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import cast
from urllib.parse import urljoin

from pydantic import HttpUrl
from selectolax.parser import HTMLParser

from jumia_scraper.schemas import ParsedListing

PARSER_VERSION = "jumia-jsonld-visible-v2"
JsonObject = dict[str, object]

VISIBLE_RATING_PATTERN = re.compile(r"^([0-5](?:\.\d+)?)\s+out of 5$", re.IGNORECASE)
VERIFIED_RATINGS_PATTERN = re.compile(r"\b([\d,]+)\s+verified ratings?\b", re.IGNORECASE)
NO_RATINGS_PATTERN = re.compile(r"\bno ratings available\b", re.IGNORECASE)


class ProductParseError(ValueError):
    pass


def _walk_json(value: object) -> list[JsonObject]:
    results: list[JsonObject] = []
    if isinstance(value, dict):
        object_value = cast(JsonObject, value)
        results.append(object_value)
        graph = object_value.get("@graph")
        if isinstance(graph, list):
            for item in cast(list[object], graph):
                results.extend(_walk_json(item))
    elif isinstance(value, list):
        for item in cast(list[object], value):
            results.extend(_walk_json(item))
    return results


def _json_ld_nodes(tree: HTMLParser) -> list[JsonObject]:
    nodes: list[JsonObject] = []
    for script in tree.css('script[type="application/ld+json"]'):
        raw = script.text(strip=True)
        if not raw:
            continue
        try:
            decoded: object = json.loads(raw)
            nodes.extend(_walk_json(decoded))
        except json.JSONDecodeError:
            continue
    return nodes


def _has_type(node: JsonObject, expected: str) -> bool:
    node_type = node.get("@type")
    if isinstance(node_type, str):
        return node_type.casefold() == expected.casefold()
    if isinstance(node_type, list):
        return any(
            str(value).casefold() == expected.casefold() for value in cast(list[object], node_type)
        )
    return False


def _to_minor_units(value: object, currency: str) -> int:
    try:
        amount = Decimal(str(value).replace(",", "").strip())
    except (InvalidOperation, AttributeError) as error:
        raise ProductParseError(f"invalid price value: {value!r}") from error

    # Supported marketplace currencies currently use two ISO minor units. Keep the currency
    # argument explicit so adding a zero- or three-decimal currency requires a deliberate change.
    if len(currency) != 3:
        raise ProductParseError(f"invalid ISO currency code: {currency!r}")
    normalized = amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return int(normalized * 100)


def _canonical_url(tree: HTMLParser, response_url: str, product: JsonObject) -> str:
    canonical = tree.css_first('link[rel="canonical"]')
    if canonical and canonical.attributes.get("href"):
        return urljoin(response_url, canonical.attributes["href"])
    product_url = product.get("url")
    if isinstance(product_url, str) and product_url:
        return urljoin(response_url, product_url)
    return response_url


def _brand_name(value: object) -> str | None:
    if isinstance(value, str):
        return value.strip() or None
    if isinstance(value, dict):
        name = cast(JsonObject, value).get("name")
        return name.strip() if isinstance(name, str) and name.strip() else None
    return None


def _category_path(nodes: list[JsonObject]) -> list[str]:
    breadcrumb = next((node for node in nodes if _has_type(node, "BreadcrumbList")), None)
    if not breadcrumb:
        return []
    elements = breadcrumb.get("itemListElement")
    if not isinstance(elements, list):
        return []

    path: list[str] = []
    for element in cast(list[object], elements):
        if not isinstance(element, dict):
            continue
        object_element = cast(JsonObject, element)
        name = object_element.get("name")
        if not isinstance(name, str):
            item = object_element.get("item")
            name = cast(JsonObject, item).get("name") if isinstance(item, dict) else None
        if isinstance(name, str) and name.strip():
            path.append(name.strip())
    return path


def _availability(value: object) -> str | None:
    if not isinstance(value, str) or not value:
        return None
    return value.rsplit("/", maxsplit=1)[-1].casefold()


def _optional_decimal(value: object) -> Decimal | None:
    if value is None:
        return None
    try:
        return Decimal(str(value))
    except InvalidOperation:
        return None


def _optional_int(value: object) -> int | None:
    if value is None:
        return None
    try:
        return int(str(value).replace(",", "").strip())
    except ValueError:
        return None


def _first_present(*values: object) -> object | None:
    return next((value for value in values if value is not None), None)


def _visible_rating_summary(tree: HTMLParser) -> tuple[Decimal | None, int | None]:
    """Read only an explicit product-level rating summary, never individual review cards."""
    for node in tree.css(".stars"):
        classes = set((node.attributes.get("class") or "").split())
        if "_al" not in classes or "-mvm" in classes:
            continue
        rating_match = VISIBLE_RATING_PATTERN.fullmatch(node.text(strip=True))
        parent = node.parent
        if rating_match is None or parent is None:
            continue
        parent_text = " ".join(parent.text(separator=" ", strip=True).split())
        count_match = VERIFIED_RATINGS_PATTERN.search(parent_text)
        if count_match is not None:
            return Decimal(rating_match.group(1)), _optional_int(count_match.group(1))
        if NO_RATINGS_PATTERN.search(parent_text) is not None:
            return Decimal("0"), 0
    return None, None


def parse_jumia_product(
    html: str | bytes,
    response_url: str,
    *,
    observed_at: datetime | None = None,
) -> ParsedListing:
    content = html.encode() if isinstance(html, str) else html
    tree = HTMLParser(content)
    nodes = _json_ld_nodes(tree)
    product = next((node for node in nodes if _has_type(node, "Product")), None)
    if product is None:
        raise ProductParseError("no Product JSON-LD object found")

    offers_value = product.get("offers")
    offers: JsonObject = {}
    if isinstance(offers_value, list):
        for item in cast(list[object], offers_value):
            if isinstance(item, dict):
                offers = cast(JsonObject, item)
                break
    elif isinstance(offers_value, dict):
        offers = cast(JsonObject, offers_value)

    identity = product.get("sku") or product.get("productID") or product.get("mpn")
    if not isinstance(identity, (str, int)) or not str(identity).strip():
        raise ProductParseError("Product JSON-LD does not expose a stable listing identity")

    name = product.get("name")
    if not isinstance(name, str) or not name.strip():
        raise ProductParseError("Product JSON-LD does not expose a title")

    price = offers.get("price") or offers.get("lowPrice")
    currency = str(offers.get("priceCurrency") or "KES").upper()
    if price is None:
        raise ProductParseError("Product JSON-LD does not expose a price")

    rating_value = product.get("aggregateRating")
    rating: JsonObject = cast(JsonObject, rating_value) if isinstance(rating_value, dict) else {}
    json_ld_rating = _optional_decimal(rating.get("ratingValue"))
    json_ld_review_count = _optional_int(
        _first_present(rating.get("reviewCount"), rating.get("ratingCount"))
    )
    visible_rating, visible_review_count = _visible_rating_summary(tree)
    resolved_rating = json_ld_rating if json_ld_rating is not None else visible_rating
    resolved_review_count = (
        json_ld_review_count if json_ld_review_count is not None else visible_review_count
    )
    inventory_value = offers.get("inventoryLevel")
    inventory: JsonObject = (
        cast(JsonObject, inventory_value) if isinstance(inventory_value, dict) else {}
    )

    optional_signals: list[object] = [
        product.get("brand"),
        resolved_rating,
        resolved_review_count,
        offers.get("availability"),
    ]
    confidence = Decimal("0.75") + Decimal("0.25") * (
        Decimal(sum(signal is not None for signal in optional_signals))
        / Decimal(len(optional_signals))
    )
    return ParsedListing(
        source_listing_id=str(identity).strip(),
        canonical_url=HttpUrl(_canonical_url(tree, response_url, product)),
        observed_at=observed_at or datetime.now(UTC),
        title=name.strip(),
        brand=_brand_name(product.get("brand")),
        category_path=_category_path(nodes),
        currency=currency,
        price_minor=_to_minor_units(price, currency),
        previous_price_minor=None,
        discount_percent=None,
        rating=resolved_rating,
        review_count=resolved_review_count,
        stock_status=_availability(offers.get("availability")),
        exposed_stock_quantity=_optional_int(inventory.get("value")),
        response_sha256=hashlib.sha256(content).hexdigest(),
        parser_version=PARSER_VERSION,
        extraction_confidence=confidence.quantize(Decimal("0.001")),
        source_payload={
            "structured_data": product,
            "extraction_sources": {
                "rating": (
                    "json_ld"
                    if json_ld_rating is not None
                    else "visible_summary"
                    if visible_rating is not None
                    else None
                ),
                "review_count": (
                    "json_ld"
                    if json_ld_review_count is not None
                    else "visible_summary"
                    if visible_review_count is not None
                    else None
                ),
            },
        },
    )
