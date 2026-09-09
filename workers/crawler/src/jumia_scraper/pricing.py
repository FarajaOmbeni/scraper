from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import or_, select
from sqlalchemy.orm import Session, joinedload

from jumia_scraper.models import (
    FeeCalculationType,
    FeeChargeType,
    FeeImportBatch,
    FeeRule,
)

BASIS_POINTS = 10_000
MAX_LISTING_PRICE_MINOR = 10_000_000_000
DEFAULT_REQUIRED_CHARGES = (
    FeeChargeType.COMMISSION,
    FeeChargeType.SHIPPING_CONTRIBUTION,
    FeeChargeType.ORDER_PROCESSING,
    FeeChargeType.PACKAGING,
)


class FeeDataUnavailableError(ValueError):
    pass


class PricingCalculationError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class RiskScenario:
    return_allowance_bps: int
    cancellation_allowance_bps: int

    def __post_init__(self) -> None:
        _validate_bps("return_allowance_bps", self.return_allowance_bps, allow_full=True)
        _validate_bps(
            "cancellation_allowance_bps", self.cancellation_allowance_bps, allow_full=True
        )
        if self.return_allowance_bps + self.cancellation_allowance_bps > BASIS_POINTS:
            raise PricingCalculationError(
                "return and cancellation allowances cannot exceed 100 percent combined"
            )


@dataclass(frozen=True, slots=True)
class FeeRuleSnapshot:
    rule_id: uuid.UUID
    import_batch_id: uuid.UUID
    source_reference: str
    imported_at: datetime
    category_key: str
    charge_type: FeeChargeType
    calculation_type: FeeCalculationType
    rate_bps: int | None
    amount_minor: int | None
    currency: str | None
    minimum_price_minor: int
    maximum_price_minor: int | None
    effective_from: date
    effective_to: date | None


@dataclass(frozen=True, slots=True)
class AppliedFee:
    charge_type: FeeChargeType
    calculation_type: FeeCalculationType
    amount_minor: int
    rate_bps: int | None
    category_key: str
    rule_id: uuid.UUID
    import_batch_id: uuid.UUID
    source_reference: str
    minimum_price_minor: int
    maximum_price_minor: int | None


@dataclass(frozen=True, slots=True)
class MarginBreakdown:
    listing_price_minor: int
    landed_cost_minor: int
    additional_cost_minor: int
    marketplace_fee_minor: int
    return_allowance_minor: int
    cancellation_allowance_minor: int
    total_cost_minor: int
    profit_minor: int
    margin_bps: int
    applied_fees: tuple[AppliedFee, ...]


@dataclass(frozen=True, slots=True)
class MaximumBuyCostResult:
    listing_price_minor: int
    target_margin_bps: int
    maximum_landed_cost_minor: int
    feasible: bool
    breakdown: MarginBreakdown


@dataclass(frozen=True, slots=True)
class FeeSchedule:
    marketplace: str
    country_code: str
    category_key: str
    currency: str
    as_of: date
    rules: tuple[FeeRuleSnapshot, ...]

    def select_rules(
        self,
        listing_price_minor: int,
        required_charge_types: tuple[FeeChargeType, ...] = DEFAULT_REQUIRED_CHARGES,
    ) -> tuple[FeeRuleSnapshot, ...]:
        _validate_positive("listing_price_minor", listing_price_minor)
        selected: list[FeeRuleSnapshot] = []
        missing: list[str] = []
        for charge_type in required_charge_types:
            candidates = [
                rule
                for rule in self.rules
                if rule.charge_type is charge_type
                and rule.category_key in {self.category_key, "*"}
                and rule.effective_from <= self.as_of
                and (rule.effective_to is None or self.as_of < rule.effective_to)
                and rule.minimum_price_minor <= listing_price_minor
                and (
                    rule.maximum_price_minor is None
                    or listing_price_minor < rule.maximum_price_minor
                )
            ]
            if not candidates:
                missing.append(charge_type.value)
                continue
            rule = max(
                candidates,
                key=lambda candidate: (
                    candidate.category_key == self.category_key,
                    candidate.imported_at,
                    candidate.effective_from,
                    str(candidate.import_batch_id),
                    str(candidate.rule_id),
                ),
            )
            if rule.calculation_type is FeeCalculationType.FIXED and rule.currency != self.currency:
                raise FeeDataUnavailableError(
                    f"{charge_type.value} rule currency {rule.currency!r} does not match "
                    f"scenario currency {self.currency!r}"
                )
            selected.append(rule)
        if missing:
            raise FeeDataUnavailableError(
                "required fee rules are unavailable for this price: " + ", ".join(missing)
            )
        return tuple(selected)


def _validate_bps(name: str, value: int, *, allow_full: bool = False) -> None:
    upper = BASIS_POINTS if allow_full else BASIS_POINTS - 1
    if value < 0 or value > upper:
        comparator = "at most 10000" if allow_full else "below 10000"
        raise PricingCalculationError(f"{name} must be non-negative and {comparator}")


def _validate_nonnegative(name: str, value: int) -> None:
    if value < 0:
        raise PricingCalculationError(f"{name} cannot be negative")


def _validate_positive(name: str, value: int) -> None:
    if value <= 0:
        raise PricingCalculationError(f"{name} must be positive")


def _percentage_amount(amount_minor: int, rate_bps: int) -> int:
    return int(
        (Decimal(amount_minor) * Decimal(rate_bps) / Decimal(BASIS_POINTS)).quantize(
            Decimal("1"), rounding=ROUND_HALF_UP
        )
    )


def _ceil_percentage_amount(amount_minor: int, rate_bps: int) -> int:
    numerator = amount_minor * rate_bps
    return (numerator + BASIS_POINTS - 1) // BASIS_POINTS


def _margin_bps(profit_minor: int, listing_price_minor: int) -> int:
    return int(
        (Decimal(profit_minor) * Decimal(BASIS_POINTS) / Decimal(listing_price_minor)).quantize(
            Decimal("1"), rounding=ROUND_HALF_UP
        )
    )


def load_fee_schedule(
    session: Session,
    *,
    marketplace: str,
    country_code: str,
    category_key: str,
    currency: str,
    as_of: date,
) -> FeeSchedule:
    normalized_marketplace = marketplace.strip().casefold()
    normalized_country = country_code.strip().upper()
    normalized_category = category_key.strip().casefold()
    normalized_currency = currency.strip().upper()
    if not normalized_marketplace or not normalized_category:
        raise PricingCalculationError("marketplace and category_key cannot be blank")
    if len(normalized_country) != 2 or not normalized_country.isalpha():
        raise PricingCalculationError("country_code must be a two-letter ISO code")
    if len(normalized_currency) != 3 or not normalized_currency.isalpha():
        raise PricingCalculationError("currency must be a three-letter ISO code")

    rules = session.scalars(
        select(FeeRule)
        .join(FeeImportBatch, FeeImportBatch.id == FeeRule.import_batch_id)
        .options(joinedload(FeeRule.import_batch))
        .where(
            FeeRule.marketplace == normalized_marketplace,
            FeeRule.country_code == normalized_country,
            FeeRule.category_key.in_({normalized_category, "*"}),
            FeeRule.effective_from <= as_of,
            or_(FeeRule.effective_to.is_(None), FeeRule.effective_to > as_of),
        )
    ).all()
    snapshots = tuple(
        FeeRuleSnapshot(
            rule_id=rule.id,
            import_batch_id=rule.import_batch_id,
            source_reference=rule.import_batch.source_reference,
            imported_at=rule.import_batch.imported_at,
            category_key=rule.category_key,
            charge_type=rule.charge_type,
            calculation_type=rule.calculation_type,
            rate_bps=rule.rate_bps,
            amount_minor=rule.amount_minor,
            currency=rule.currency,
            minimum_price_minor=rule.minimum_price_minor,
            maximum_price_minor=rule.maximum_price_minor,
            effective_from=rule.effective_from,
            effective_to=rule.effective_to,
        )
        for rule in rules
    )
    return FeeSchedule(
        marketplace=normalized_marketplace,
        country_code=normalized_country,
        category_key=normalized_category,
        currency=normalized_currency,
        as_of=as_of,
        rules=snapshots,
    )


def _applied_fee(rule: FeeRuleSnapshot, listing_price_minor: int) -> AppliedFee:
    if rule.calculation_type is FeeCalculationType.PERCENTAGE:
        if rule.rate_bps is None:
            raise FeeDataUnavailableError(f"percentage rule {rule.rule_id} has no rate")
        amount_minor = _percentage_amount(listing_price_minor, rule.rate_bps)
    else:
        if rule.amount_minor is None:
            raise FeeDataUnavailableError(f"fixed rule {rule.rule_id} has no amount")
        amount_minor = rule.amount_minor
    return AppliedFee(
        charge_type=rule.charge_type,
        calculation_type=rule.calculation_type,
        amount_minor=amount_minor,
        rate_bps=rule.rate_bps,
        category_key=rule.category_key,
        rule_id=rule.rule_id,
        import_batch_id=rule.import_batch_id,
        source_reference=rule.source_reference,
        minimum_price_minor=rule.minimum_price_minor,
        maximum_price_minor=rule.maximum_price_minor,
    )


def calculate_margin(
    schedule: FeeSchedule,
    *,
    listing_price_minor: int,
    landed_cost_minor: int,
    risk: RiskScenario,
    additional_cost_minor: int = 0,
    required_charge_types: tuple[FeeChargeType, ...] = DEFAULT_REQUIRED_CHARGES,
) -> MarginBreakdown:
    _validate_positive("listing_price_minor", listing_price_minor)
    _validate_nonnegative("landed_cost_minor", landed_cost_minor)
    _validate_nonnegative("additional_cost_minor", additional_cost_minor)
    selected_rules = schedule.select_rules(listing_price_minor, required_charge_types)
    applied_fees = tuple(_applied_fee(rule, listing_price_minor) for rule in selected_rules)
    marketplace_fee_minor = sum(fee.amount_minor for fee in applied_fees)
    return_allowance_minor = _percentage_amount(listing_price_minor, risk.return_allowance_bps)
    cancellation_allowance_minor = _percentage_amount(
        listing_price_minor, risk.cancellation_allowance_bps
    )
    total_cost_minor = (
        landed_cost_minor
        + additional_cost_minor
        + marketplace_fee_minor
        + return_allowance_minor
        + cancellation_allowance_minor
    )
    profit_minor = listing_price_minor - total_cost_minor
    return MarginBreakdown(
        listing_price_minor=listing_price_minor,
        landed_cost_minor=landed_cost_minor,
        additional_cost_minor=additional_cost_minor,
        marketplace_fee_minor=marketplace_fee_minor,
        return_allowance_minor=return_allowance_minor,
        cancellation_allowance_minor=cancellation_allowance_minor,
        total_cost_minor=total_cost_minor,
        profit_minor=profit_minor,
        margin_bps=_margin_bps(profit_minor, listing_price_minor),
        applied_fees=applied_fees,
    )


def maximum_buying_cost(
    schedule: FeeSchedule,
    *,
    listing_price_minor: int,
    target_margin_bps: int,
    risk: RiskScenario,
    additional_cost_minor: int = 0,
    required_charge_types: tuple[FeeChargeType, ...] = DEFAULT_REQUIRED_CHARGES,
) -> MaximumBuyCostResult:
    _validate_bps("target_margin_bps", target_margin_bps)
    _validate_nonnegative("additional_cost_minor", additional_cost_minor)
    zero_cost = calculate_margin(
        schedule,
        listing_price_minor=listing_price_minor,
        landed_cost_minor=0,
        risk=risk,
        additional_cost_minor=additional_cost_minor,
        required_charge_types=required_charge_types,
    )
    required_profit_minor = _ceil_percentage_amount(listing_price_minor, target_margin_bps)
    available_minor = (
        listing_price_minor
        - zero_cost.marketplace_fee_minor
        - zero_cost.return_allowance_minor
        - zero_cost.cancellation_allowance_minor
        - additional_cost_minor
        - required_profit_minor
    )
    maximum_cost_minor = max(0, available_minor)
    breakdown = calculate_margin(
        schedule,
        listing_price_minor=listing_price_minor,
        landed_cost_minor=maximum_cost_minor,
        risk=risk,
        additional_cost_minor=additional_cost_minor,
        required_charge_types=required_charge_types,
    )
    return MaximumBuyCostResult(
        listing_price_minor=listing_price_minor,
        target_margin_bps=target_margin_bps,
        maximum_landed_cost_minor=maximum_cost_minor,
        feasible=available_minor >= 0,
        breakdown=breakdown,
    )


def _price_boundaries(schedule: FeeSchedule) -> list[int]:
    boundaries = {0}
    for rule in schedule.rules:
        boundaries.add(rule.minimum_price_minor)
        if rule.maximum_price_minor is not None:
            boundaries.add(rule.maximum_price_minor)
    return sorted(boundaries)


def _meets_target(breakdown: MarginBreakdown, target_margin_bps: int) -> bool:
    return (
        breakdown.profit_minor * BASIS_POINTS >= breakdown.listing_price_minor * target_margin_bps
    )


def _find_interval_price(
    schedule: FeeSchedule,
    *,
    lower: int,
    upper_exclusive: int | None,
    landed_cost_minor: int,
    target_margin_bps: int,
    risk: RiskScenario,
    additional_cost_minor: int,
    required_charge_types: tuple[FeeChargeType, ...],
) -> MarginBreakdown | None:
    def calculate(price: int) -> MarginBreakdown:
        return calculate_margin(
            schedule,
            listing_price_minor=price,
            landed_cost_minor=landed_cost_minor,
            risk=risk,
            additional_cost_minor=additional_cost_minor,
            required_charge_types=required_charge_types,
        )

    low = max(1, lower)
    if upper_exclusive is not None:
        high = upper_exclusive - 1
        if high < low or not _meets_target(calculate(high), target_margin_bps):
            return None
    else:
        high = max(low, landed_cost_minor + additional_cost_minor + 1)
        high = min(high, MAX_LISTING_PRICE_MINOR)
        while not _meets_target(calculate(high), target_margin_bps):
            if high >= MAX_LISTING_PRICE_MINOR:
                return None
            high = min(MAX_LISTING_PRICE_MINOR, max(high + 1, high * 2))

    while low < high:
        middle = (low + high) // 2
        if _meets_target(calculate(middle), target_margin_bps):
            high = middle
        else:
            low = middle + 1
    result = calculate(low)
    return result if _meets_target(result, target_margin_bps) else None


def required_listing_price(
    schedule: FeeSchedule,
    *,
    landed_cost_minor: int,
    target_margin_bps: int,
    risk: RiskScenario,
    additional_cost_minor: int = 0,
    required_charge_types: tuple[FeeChargeType, ...] = DEFAULT_REQUIRED_CHARGES,
) -> MarginBreakdown:
    _validate_nonnegative("landed_cost_minor", landed_cost_minor)
    _validate_nonnegative("additional_cost_minor", additional_cost_minor)
    _validate_bps("target_margin_bps", target_margin_bps)
    boundaries = _price_boundaries(schedule)
    results: list[MarginBreakdown] = []
    complete_interval_found = False
    for index, lower in enumerate(boundaries):
        upper = boundaries[index + 1] if index + 1 < len(boundaries) else None
        try:
            schedule.select_rules(max(1, lower), required_charge_types)
        except FeeDataUnavailableError:
            continue
        complete_interval_found = True
        result = _find_interval_price(
            schedule,
            lower=lower,
            upper_exclusive=upper,
            landed_cost_minor=landed_cost_minor,
            target_margin_bps=target_margin_bps,
            risk=risk,
            additional_cost_minor=additional_cost_minor,
            required_charge_types=required_charge_types,
        )
        if result is not None:
            results.append(result)
    if results:
        return min(results, key=lambda result: result.listing_price_minor)
    if not complete_interval_found:
        raise FeeDataUnavailableError("no price interval has every required fee rule")
    raise PricingCalculationError(
        f"target margin is not achievable below {MAX_LISTING_PRICE_MINOR} minor units"
    )
