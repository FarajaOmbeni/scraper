from __future__ import annotations

import gzip
import re
from io import BytesIO
from urllib.parse import urlsplit
from xml.etree import ElementTree

JUMIA_SITEMAP_INDEX_URL = "https://static.jumia.co.ke/index-sitemap.xml"
PRODUCT_SITEMAP_PATH = re.compile(r"^/products-sitemap(?:-([1-9][0-9]*))?\.xml\.gz$")
PRODUCT_PATH = re.compile(r"^/[A-Za-z0-9._~-]+-(?:mpg)?[0-9]+\.html$")
FORBIDDEN_XML_DECLARATION = re.compile(rb"<!\s*(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)


class SitemapParseError(ValueError):
    pass


def _local_name(tag: str) -> str:
    return tag.rsplit("}", maxsplit=1)[-1]


def _xml_bytes(body: bytes, max_decompressed_bytes: int) -> bytes:
    try:
        if body.startswith(b"\x1f\x8b"):
            with gzip.GzipFile(fileobj=BytesIO(body)) as compressed:
                content = compressed.read(max_decompressed_bytes + 1)
        else:
            content = body[: max_decompressed_bytes + 1]
    except (EOFError, OSError) as error:
        raise SitemapParseError("invalid gzip sitemap response") from error

    if len(content) > max_decompressed_bytes:
        raise SitemapParseError("sitemap exceeds the decompressed size limit")
    if FORBIDDEN_XML_DECLARATION.search(content):
        raise SitemapParseError("DTD and entity declarations are not allowed in sitemaps")
    return content


def _xml_root(body: bytes, max_decompressed_bytes: int) -> ElementTree.Element:
    try:
        return ElementTree.fromstring(_xml_bytes(body, max_decompressed_bytes))
    except ElementTree.ParseError as error:
        raise SitemapParseError("invalid sitemap XML") from error


def _direct_location(element: ElementTree.Element) -> str | None:
    for child in element:
        if _local_name(child.tag) == "loc" and child.text:
            return child.text.strip()
    return None


def is_product_sitemap_url(url: str) -> bool:
    try:
        parsed = urlsplit(url)
        port = parsed.port
    except ValueError:
        return False
    return bool(
        parsed.scheme == "https"
        and parsed.hostname == "static.jumia.co.ke"
        and port is None
        and parsed.netloc == "static.jumia.co.ke"
        and parsed.username is None
        and parsed.password is None
        and not parsed.query
        and not parsed.fragment
        and PRODUCT_SITEMAP_PATH.fullmatch(parsed.path)
    )


def is_jumia_product_url(url: str) -> bool:
    try:
        parsed = urlsplit(url)
        port = parsed.port
    except ValueError:
        return False
    return bool(
        parsed.scheme == "https"
        and parsed.hostname == "www.jumia.co.ke"
        and port is None
        and parsed.netloc == "www.jumia.co.ke"
        and parsed.username is None
        and parsed.password is None
        and not parsed.query
        and not parsed.fragment
        and "--" not in parsed.path
        and PRODUCT_PATH.fullmatch(parsed.path)
    )


def _sitemap_sort_key(url: str) -> int:
    match = PRODUCT_SITEMAP_PATH.fullmatch(urlsplit(url).path)
    if match is None:
        raise SitemapParseError(f"invalid product sitemap URL: {url}")
    shard = match.group(1)
    return 0 if shard is None else int(shard)


def parse_sitemap_index(
    body: bytes,
    *,
    max_decompressed_bytes: int,
    shard_offset: int,
    max_sitemaps: int,
) -> list[str]:
    root = _xml_root(body, max_decompressed_bytes)
    if _local_name(root.tag) != "sitemapindex":
        raise SitemapParseError("expected a sitemap index")

    locations: set[str] = set()
    for element in root:
        if _local_name(element.tag) != "sitemap":
            continue
        location = _direct_location(element)
        if location and is_product_sitemap_url(location):
            locations.add(location)

    ordered = sorted(locations, key=_sitemap_sort_key)
    if not ordered:
        raise SitemapParseError("sitemap index lists no product sitemaps")
    # The persisted cursor only ever advances. Once it passes the last shard (or Jumia publishes
    # fewer shards than before), discovery wraps to the start instead of failing the whole run.
    start = shard_offset % len(ordered)
    count = min(max_sitemaps, len(ordered))
    return [ordered[(start + index) % len(ordered)] for index in range(count)]


def parse_product_sitemap(
    body: bytes,
    *,
    max_decompressed_bytes: int,
    max_urls: int,
) -> list[str]:
    root = _xml_root(body, max_decompressed_bytes)
    if _local_name(root.tag) != "urlset":
        raise SitemapParseError("expected a product sitemap URL set")

    results: list[str] = []
    seen: set[str] = set()
    for element in root:
        if _local_name(element.tag) != "url":
            continue
        location = _direct_location(element)
        if not location or location in seen or not is_jumia_product_url(location):
            continue
        seen.add(location)
        results.append(location)
        if len(results) >= max_urls:
            break
    return results
