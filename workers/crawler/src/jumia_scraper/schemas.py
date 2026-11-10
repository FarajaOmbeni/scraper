from __future__ import annotations

import hashlib
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field, HttpUrl, model_validator


class ParsedListing(BaseModel):
    source: str = "jumia_ke"
    source_listing_id: str = Field(min_length=1, max_length=255)
    canonical_url: HttpUrl
    observed_at: datetime
    title: str = Field(min_length=1)
    brand: str | None = None
    category_path: list[str] = Field(default_factory=list)
    currency: str = Field(min_length=3, max_length=3)
    price_minor: int = Field(ge=0)
    previous_price_minor: int | None = Field(default=None, ge=0)
    discount_percent: Decimal | None = Field(default=None, ge=0, le=100)
    rating: Decimal | None = Field(default=None, ge=0, le=5)
    review_count: int | None = Field(default=None, ge=0)
    stock_status: str | None = None
    exposed_stock_quantity: int | None = Field(default=None, ge=0)
    response_sha256: str = Field(min_length=64, max_length=64)
    parser_version: str
    extraction_confidence: Decimal = Field(ge=0, le=1)
    source_payload: dict[str, Any] = Field(default_factory=dict)


class CrawledResponse(BaseModel):
    """Internal response envelope retained even when product parsing fails."""

    source: str = "jumia_ke"
    requested_url: HttpUrl | None = None
    response_url: HttpUrl
    fetched_at: datetime
    http_status: int = Field(ge=100, le=599)
    content_type: str = "application/octet-stream"
    response_headers: dict[str, str] = Field(default_factory=dict)
    body: bytes
    parsed_listing: ParsedListing | None = None
    parse_error_type: str | None = None
    parse_error_message: str | None = None

    @model_validator(mode="after")
    def validate_outcome_and_integrity(self) -> CrawledResponse:
        has_error = bool(self.parse_error_type and self.parse_error_message)
        if (self.parsed_listing is None) == (not has_error):
            raise ValueError("response must contain either a parsed listing or a parse error")

        if self.parsed_listing is not None:
            content_hash = hashlib.sha256(self.body).hexdigest()
            if self.parsed_listing.response_sha256 != content_hash:
                raise ValueError("parsed listing content hash does not match response body")
        return self

    @property
    def target_url(self) -> str:
        """Return the monitoring URL that initiated the fetch, including across redirects."""
        return str(self.requested_url or self.response_url)


class DiscoveryCandidate(BaseModel):
    source: str = "jumia_ke"
    discovered_url: HttpUrl
    source_sitemap: HttpUrl


class PersistenceResult(BaseModel):
    listing_id: UUID
    observation_id: UUID
    inserted: bool


class ParsedCategoryRankItem(BaseModel):
    source_listing_id: str = Field(min_length=1, max_length=255)
    canonical_url: HttpUrl
    position_on_page: int = Field(ge=1, le=100)
    tracking_position: int = Field(ge=1, le=100)
    # Position across pages in Jumia's default (Popularity) order; None for legacy rows.
    absolute_position: int | None = Field(default=None, ge=1, le=300)
    # Optional listing-card signals. Missing values stay None and are never imputed.
    title: str | None = Field(default=None, max_length=500)
    brand: str | None = Field(default=None, max_length=255)
    price_minor: int | None = Field(default=None, gt=0)
    previous_price_minor: int | None = Field(default=None, gt=0)
    discount_percent: int | None = Field(default=None, ge=0, le=99)
    rating: Decimal | None = Field(default=None, ge=0, le=5)
    review_count: int | None = Field(default=None, ge=0)
    is_official_store: bool | None = None
    low_stock: bool | None = None
    has_multiple_offers: bool | None = None
    tags: str | None = Field(default=None, max_length=500)


class ParsedCategoryRankPage(BaseModel):
    source: Literal["jumia_ke"] = "jumia_ke"
    category_key: str = Field(min_length=1, max_length=255)
    category_name: str = Field(min_length=1, max_length=255)
    category_url: HttpUrl
    market_key: str | None = Field(default=None, max_length=64)
    page_number: int = Field(default=1, ge=1, le=3)
    observed_at: datetime
    response_sha256: str = Field(min_length=64, max_length=64)
    parser_version: str
    rank_type: Literal["visible_category_position"] = "visible_category_position"
    items: list[ParsedCategoryRankItem] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def validate_rank_items(self) -> ParsedCategoryRankPage:
        positions = [item.position_on_page for item in self.items]
        expected = list(range(1, len(self.items) + 1))
        if positions != expected:
            raise ValueError("category positions must be unique and contiguous from one")
        if any(item.tracking_position != item.position_on_page for item in self.items):
            raise ValueError("tracking position must match visible DOM position")
        listing_ids = [item.source_listing_id for item in self.items]
        if len(listing_ids) != len(set(listing_ids)):
            raise ValueError("category rank page contains duplicate listing IDs")
        urls = [str(item.canonical_url) for item in self.items]
        if len(urls) != len(set(urls)):
            raise ValueError("category rank page contains duplicate product URLs")
        return self


class RankPersistenceResult(BaseModel):
    snapshot_id: UUID
    observation_count: int = Field(ge=0)
    inserted: bool
