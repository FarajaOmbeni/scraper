from __future__ import annotations

import csv
import hashlib
import io
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

from pydantic import BaseModel, ConfigDict, ValidationError, field_validator, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from jumia_scraper.models import (
    FeeCalculationType,
    FeeChargeType,
    FeeImportBatch,
    FeeRule,
)

MAX_IMPORT_ROWS = 10_000
MARKETPLACE_PATTERN = re.compile(r"^[a-z0-9_]{2,32}$")


class FeeRuleImportError(ValueError):
    pass


class FeeRuleInput(BaseModel):
    """One reviewed, effective-dated rule from the operator CSV."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    category_key: str
    category_name: str
    charge_type: FeeChargeType
    calculation_type: FeeCalculationType
    rate_percent: Decimal | None = None
    amount_minor: int | None = None
    currency: str | None = None
    minimum_price_minor: int = 0
    maximum_price_minor: int | None = None
    effective_from: date
    effective_to: date | None = None
    notes: str | None = None

    @field_validator(
        "rate_percent",
        "amount_minor",
        "currency",
        "maximum_price_minor",
        "effective_to",
        "notes",
        mode="before",
    )
    @classmethod
    def blank_optional_value_is_none(cls, value: object) -> object | None:
        return None if isinstance(value, str) and not value.strip() else value

    @field_validator("category_key")
    @classmethod
    def normalize_category_key(cls, value: str) -> str:
        normalized = value.strip().casefold()
        if not normalized or len(normalized) > 255:
            raise ValueError("category_key must contain 1 to 255 characters")
        return normalized

    @field_validator("category_name")
    @classmethod
    def validate_category_name(cls, value: str) -> str:
        if not value or len(value) > 255:
            raise ValueError("category_name must contain 1 to 255 characters")
        return value

    @field_validator("currency")
    @classmethod
    def normalize_currency(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.upper()
        if len(normalized) != 3 or not normalized.isalpha():
            raise ValueError("currency must be a three-letter ISO code")
        return normalized

    @model_validator(mode="after")
    def validate_rule_shape(self) -> FeeRuleInput:
        if self.minimum_price_minor < 0:
            raise ValueError("minimum_price_minor cannot be negative")
        if (
            self.maximum_price_minor is not None
            and self.maximum_price_minor <= self.minimum_price_minor
        ):
            raise ValueError("maximum_price_minor must be greater than minimum_price_minor")
        if self.effective_to is not None and self.effective_to <= self.effective_from:
            raise ValueError("effective_to must be later than effective_from")

        if self.calculation_type is FeeCalculationType.PERCENTAGE:
            if self.rate_percent is None:
                raise ValueError("percentage rules require rate_percent")
            if self.amount_minor is not None or self.currency is not None:
                raise ValueError("percentage rules cannot define amount_minor or currency")
            scaled = self.rate_percent * 100
            if scaled != scaled.to_integral_value():
                raise ValueError("rate_percent supports at most two decimal places")
            if not Decimal("0") <= self.rate_percent <= Decimal("100"):
                raise ValueError("rate_percent must be between 0 and 100")
        else:
            if self.rate_percent is not None:
                raise ValueError("fixed rules cannot define rate_percent")
            if self.amount_minor is None or self.amount_minor < 0:
                raise ValueError("fixed rules require a non-negative amount_minor")
            if self.currency is None:
                raise ValueError("fixed rules require currency")
        return self

    @property
    def rate_bps(self) -> int | None:
        if self.rate_percent is None:
            return None
        return int(self.rate_percent * 100)


class FeeImportMetadata(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    marketplace: str = "jumia_ke"
    country_code: str = "KE"
    source_reference: str
    imported_by: str

    @field_validator("marketplace")
    @classmethod
    def normalize_marketplace(cls, value: str) -> str:
        normalized = value.casefold()
        if MARKETPLACE_PATTERN.fullmatch(normalized) is None:
            raise ValueError("marketplace must use 2-32 lowercase letters, digits or underscores")
        return normalized

    @field_validator("country_code")
    @classmethod
    def normalize_country_code(cls, value: str) -> str:
        normalized = value.upper()
        if len(normalized) != 2 or not normalized.isalpha():
            raise ValueError("country_code must be a two-letter ISO code")
        return normalized

    @field_validator("source_reference", "imported_by")
    @classmethod
    def require_provenance(cls, value: str) -> str:
        if not value:
            raise ValueError("value cannot be blank")
        return value

    @field_validator("imported_by")
    @classmethod
    def validate_imported_by_length(cls, value: str) -> str:
        if len(value) > 255:
            raise ValueError("imported_by cannot exceed 255 characters")
        return value


@dataclass(frozen=True, slots=True)
class LoadedFeeRules:
    rows: tuple[FeeRuleInput, ...]
    source_sha256: str


@dataclass(frozen=True, slots=True)
class FeeImportResult:
    valid_rule_count: int
    source_sha256: str
    applied: bool
    created: bool
    batch_id: str | None


def _date_ranges_overlap(
    left_start: date,
    left_end: date | None,
    right_start: date,
    right_end: date | None,
) -> bool:
    return (left_end is None or right_start < left_end) and (
        right_end is None or left_start < right_end
    )


def _price_ranges_overlap(
    left_start: int,
    left_end: int | None,
    right_start: int,
    right_end: int | None,
) -> bool:
    return (left_end is None or right_start < left_end) and (
        right_end is None or left_start < right_end
    )


def _rules_overlap(left: FeeRuleInput, right: FeeRuleInput) -> bool:
    return (
        left.category_key == right.category_key
        and left.charge_type == right.charge_type
        and _date_ranges_overlap(
            left.effective_from,
            left.effective_to,
            right.effective_from,
            right.effective_to,
        )
        and _price_ranges_overlap(
            left.minimum_price_minor,
            left.maximum_price_minor,
            right.minimum_price_minor,
            right.maximum_price_minor,
        )
    )


def _validate_unambiguous_rows(rows: tuple[FeeRuleInput, ...]) -> None:
    grouped: dict[tuple[str, FeeChargeType], list[FeeRuleInput]] = {}
    for row in rows:
        key = (row.category_key, row.charge_type)
        for other in grouped.setdefault(key, []):
            if _rules_overlap(row, other):
                raise FeeRuleImportError(
                    "overlapping fee rules for "
                    f"category={row.category_key!r}, charge_type={row.charge_type.value!r}"
                )
        grouped[key].append(row)


def load_fee_rule_csv(path: Path) -> LoadedFeeRules:
    content = path.read_bytes()
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise FeeRuleImportError("fee rule CSV must be UTF-8 encoded") from error

    reader = csv.DictReader(io.StringIO(text))
    if reader.fieldnames is None:
        raise FeeRuleImportError("fee rule CSV must include a header row")
    if len(reader.fieldnames) != len(set(reader.fieldnames)):
        raise FeeRuleImportError("fee rule CSV contains duplicate headers")

    known_fields = set(FeeRuleInput.model_fields)
    unknown_fields = set(reader.fieldnames) - known_fields
    if unknown_fields:
        raise FeeRuleImportError(
            f"fee rule CSV contains unknown columns: {', '.join(sorted(unknown_fields))}"
        )
    required_fields = {
        name for name, field in FeeRuleInput.model_fields.items() if field.is_required()
    }
    missing_fields = required_fields - set(reader.fieldnames)
    if missing_fields:
        raise FeeRuleImportError(
            f"fee rule CSV is missing required columns: {', '.join(sorted(missing_fields))}"
        )

    rows: list[FeeRuleInput] = []
    for line_number, raw_row in enumerate(reader, start=2):
        if None in raw_row:
            raise FeeRuleImportError(f"line {line_number}: too many CSV values")
        values = {key: value for key, value in raw_row.items() if key is not None}
        if not any(value and value.strip() for value in values.values()):
            continue
        try:
            rows.append(FeeRuleInput.model_validate(values))
        except ValidationError as error:
            raise FeeRuleImportError(f"line {line_number}: {error}") from error
        if len(rows) > MAX_IMPORT_ROWS:
            raise FeeRuleImportError(f"fee rule CSV exceeds the {MAX_IMPORT_ROWS}-row limit")

    if not rows:
        raise FeeRuleImportError("fee rule CSV contains no rules")
    loaded_rows = tuple(rows)
    _validate_unambiguous_rows(loaded_rows)
    return LoadedFeeRules(
        rows=loaded_rows,
        source_sha256=hashlib.sha256(content).hexdigest(),
    )


def import_fee_rules(
    session: Session,
    loaded: LoadedFeeRules,
    metadata: FeeImportMetadata,
    *,
    apply: bool = False,
    imported_at: datetime | None = None,
) -> FeeImportResult:
    existing_batch = session.scalar(
        select(FeeImportBatch).where(
            FeeImportBatch.marketplace == metadata.marketplace,
            FeeImportBatch.country_code == metadata.country_code,
            FeeImportBatch.source_sha256 == loaded.source_sha256,
        )
    )
    if existing_batch is not None:
        return FeeImportResult(
            valid_rule_count=existing_batch.row_count,
            source_sha256=loaded.source_sha256,
            applied=apply,
            created=False,
            batch_id=str(existing_batch.id),
        )

    if not apply:
        return FeeImportResult(
            valid_rule_count=len(loaded.rows),
            source_sha256=loaded.source_sha256,
            applied=False,
            created=False,
            batch_id=None,
        )

    batch = FeeImportBatch(
        marketplace=metadata.marketplace,
        country_code=metadata.country_code,
        source_reference=metadata.source_reference,
        source_sha256=loaded.source_sha256,
        imported_by=metadata.imported_by,
        row_count=len(loaded.rows),
        imported_at=imported_at or datetime.now(UTC),
    )
    session.add(batch)
    session.flush()
    for row in loaded.rows:
        session.add(
            FeeRule(
                import_batch_id=batch.id,
                marketplace=metadata.marketplace,
                country_code=metadata.country_code,
                category_key=row.category_key,
                category_name=row.category_name,
                charge_type=row.charge_type,
                calculation_type=row.calculation_type,
                rate_bps=row.rate_bps,
                amount_minor=row.amount_minor,
                currency=row.currency,
                minimum_price_minor=row.minimum_price_minor,
                maximum_price_minor=row.maximum_price_minor,
                effective_from=row.effective_from,
                effective_to=row.effective_to,
                notes=row.notes,
            )
        )
    session.flush()
    return FeeImportResult(
        valid_rule_count=len(loaded.rows),
        source_sha256=loaded.source_sha256,
        applied=True,
        created=True,
        batch_id=str(batch.id),
    )
