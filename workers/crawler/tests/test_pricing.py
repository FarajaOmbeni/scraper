from __future__ import annotations

import json
import uuid
from datetime import UTC, date, datetime
from pathlib import Path

import jumia_scraper.cli as cli_module
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from jumia_scraper.cli import app
from jumia_scraper.config import CrawlerSettings
from jumia_scraper.fees import FeeImportMetadata, import_fee_rules, load_fee_rule_csv
from jumia_scraper.models import Base, FeeCalculationType, FeeChargeType
from jumia_scraper.pricing import (
    BASIS_POINTS,
    FeeDataUnavailableError,
    FeeRuleSnapshot,
    FeeSchedule,
    PricingCalculationError,
    RiskScenario,
    calculate_margin,
    load_fee_schedule,
    maximum_buying_cost,
    required_listing_price,
)
from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session
from typer.testing import CliRunner

AS_OF = date(2026, 9, 1)
IMPORTED_AT = datetime(2026, 8, 27, 12, 0, tzinfo=UTC)
FEE_CSV_HEADER = (
    "category_key,category_name,charge_type,calculation_type,rate_percent,amount_minor,"
    "currency,minimum_price_minor,maximum_price_minor,effective_from,effective_to,notes\n"
)
STANDARD_FEE_ROWS = (
    "*,All,commission,percentage,10,,,0,,2026-09-01,,Initial\n"
    "*,All,shipping_contribution,fixed,,2000,KES,0,,2026-09-01,,Initial\n"
    "*,All,order_processing,fixed,,1000,KES,0,,2026-09-01,,Initial\n"
    "*,All,packaging,fixed,,500,KES,0,,2026-09-01,,Initial\n"
)


def _rule(
    charge_type: FeeChargeType,
    *,
    calculation_type: FeeCalculationType,
    rate_bps: int | None = None,
    amount_minor: int | None = None,
    category_key: str = "*",
    minimum_price_minor: int = 0,
    maximum_price_minor: int | None = None,
    currency: str | None = None,
    imported_at: datetime = IMPORTED_AT,
    effective_from: date = AS_OF,
    sequence: int = 1,
) -> FeeRuleSnapshot:
    return FeeRuleSnapshot(
        rule_id=uuid.UUID(int=sequence),
        import_batch_id=uuid.UUID(int=10_000 + sequence),
        source_reference=f"fixture://schedule/{sequence}",
        imported_at=imported_at,
        category_key=category_key,
        charge_type=charge_type,
        calculation_type=calculation_type,
        rate_bps=rate_bps,
        amount_minor=amount_minor,
        currency=currency,
        minimum_price_minor=minimum_price_minor,
        maximum_price_minor=maximum_price_minor,
        effective_from=effective_from,
        effective_to=None,
    )


def _schedule(*rules: FeeRuleSnapshot) -> FeeSchedule:
    return FeeSchedule(
        marketplace="jumia_ke",
        country_code="KE",
        category_key="phones",
        currency="KES",
        as_of=AS_OF,
        rules=rules or _standard_rules(),
    )


def _standard_rules() -> tuple[FeeRuleSnapshot, ...]:
    return (
        _rule(
            FeeChargeType.COMMISSION,
            calculation_type=FeeCalculationType.PERCENTAGE,
            rate_bps=1000,
            sequence=1,
        ),
        _rule(
            FeeChargeType.SHIPPING_CONTRIBUTION,
            calculation_type=FeeCalculationType.FIXED,
            amount_minor=2000,
            currency="KES",
            sequence=2,
        ),
        _rule(
            FeeChargeType.ORDER_PROCESSING,
            calculation_type=FeeCalculationType.FIXED,
            amount_minor=1000,
            currency="KES",
            sequence=3,
        ),
        _rule(
            FeeChargeType.PACKAGING,
            calculation_type=FeeCalculationType.FIXED,
            amount_minor=500,
            currency="KES",
            sequence=4,
        ),
    )


@pytest.mark.parametrize(
    (
        "price",
        "landed",
        "return_bps",
        "cancel_bps",
        "additional",
        "fees",
        "return_cost",
        "cancel_cost",
        "profit",
        "margin_bps",
    ),
    [
        (10000, 4000, 0, 0, 0, 4500, 0, 0, 1500, 1500),
        (10000, 4000, 500, 200, 0, 4500, 500, 200, 800, 800),
        (15000, 5000, 0, 0, 0, 5000, 0, 0, 5000, 3333),
        (9999, 2500, 0, 0, 0, 4500, 0, 0, 2999, 2999),
        (12345, 6000, 250, 100, 300, 4735, 309, 123, 878, 711),
        (20000, 10000, 1000, 0, 500, 5500, 2000, 0, 2000, 1000),
        (5000, 1000, 0, 0, 0, 4000, 0, 0, 0, 0),
        (50000, 25000, 500, 500, 0, 8500, 2500, 2500, 11500, 2300),
        (7500, 3500, 300, 0, 200, 4250, 225, 0, -675, -900),
        (33333, 15000, 333, 167, 0, 6833, 1110, 557, 9833, 2950),
        (10001, 0, 0, 0, 0, 4500, 0, 0, 5501, 5500),
        (25000, 8000, 1250, 250, 1000, 6000, 3125, 625, 6250, 2500),
        (99999, 50000, 0, 0, 0, 13500, 0, 0, 36499, 3650),
        (101, 0, 0, 0, 0, 3510, 0, 0, -3409, -337525),
        (1000, 100, 50, 50, 0, 3600, 5, 5, -2710, -27100),
        (12000, 7000, 0, 0, 0, 4700, 0, 0, 300, 250),
        (40000, 10000, 2000, 1000, 500, 7500, 8000, 4000, 10000, 2500),
        (8000, 2000, 400, 80, 0, 4300, 320, 64, 1316, 1645),
        (17500, 9000, 175, 175, 250, 5250, 306, 306, 2388, 1365),
        (60000, 30000, 3000, 0, 2000, 9500, 18000, 0, 500, 83),
    ],
)
def test_golden_margin_examples(
    price: int,
    landed: int,
    return_bps: int,
    cancel_bps: int,
    additional: int,
    fees: int,
    return_cost: int,
    cancel_cost: int,
    profit: int,
    margin_bps: int,
) -> None:
    result = calculate_margin(
        _schedule(),
        listing_price_minor=price,
        landed_cost_minor=landed,
        risk=RiskScenario(return_bps, cancel_bps),
        additional_cost_minor=additional,
    )

    assert result.marketplace_fee_minor == fees
    assert result.return_allowance_minor == return_cost
    assert result.cancellation_allowance_minor == cancel_cost
    assert result.profit_minor == profit
    assert result.margin_bps == margin_bps
    assert result.total_cost_minor + result.profit_minor == price
    assert len(result.applied_fees) == 4


def test_required_price_and_maximum_buy_cost_are_inverse_scenarios() -> None:
    schedule = _schedule()
    risk = RiskScenario(0, 0)

    required = required_listing_price(
        schedule,
        landed_cost_minor=4000,
        target_margin_bps=2000,
        risk=risk,
    )
    maximum = maximum_buying_cost(
        schedule,
        listing_price_minor=10000,
        target_margin_bps=2000,
        risk=risk,
    )

    assert required.listing_price_minor == 10714
    assert required.profit_minor * BASIS_POINTS >= required.listing_price_minor * 2000
    assert maximum.maximum_landed_cost_minor == 3500
    assert maximum.feasible is True
    assert maximum.breakdown.margin_bps == 2000


def test_price_tiers_are_resolved_at_exclusive_boundary() -> None:
    base = list(_standard_rules())
    base = [rule for rule in base if rule.charge_type is not FeeChargeType.ORDER_PROCESSING]
    base.extend(
        [
            _rule(
                FeeChargeType.ORDER_PROCESSING,
                calculation_type=FeeCalculationType.FIXED,
                amount_minor=1000,
                currency="KES",
                maximum_price_minor=10000,
                sequence=30,
            ),
            _rule(
                FeeChargeType.ORDER_PROCESSING,
                calculation_type=FeeCalculationType.FIXED,
                amount_minor=2000,
                currency="KES",
                minimum_price_minor=10000,
                sequence=31,
            ),
        ]
    )
    schedule = _schedule(*base)

    below = calculate_margin(
        schedule,
        listing_price_minor=9999,
        landed_cost_minor=0,
        risk=RiskScenario(0, 0),
    )
    at_boundary = calculate_margin(
        schedule,
        listing_price_minor=10000,
        landed_cost_minor=0,
        risk=RiskScenario(0, 0),
    )
    required = required_listing_price(
        schedule,
        landed_cost_minor=5000,
        target_margin_bps=2000,
        risk=RiskScenario(0, 0),
    )

    assert below.marketplace_fee_minor == 4500
    assert at_boundary.marketplace_fee_minor == 5500
    assert required.listing_price_minor == 13572


def test_exact_category_and_latest_source_version_take_precedence() -> None:
    earlier = IMPORTED_AT
    later = datetime(2026, 8, 28, 12, 0, tzinfo=UTC)
    schedule = _schedule(
        _rule(
            FeeChargeType.COMMISSION,
            calculation_type=FeeCalculationType.PERCENTAGE,
            rate_bps=1000,
            imported_at=earlier,
            sequence=40,
        ),
        _rule(
            FeeChargeType.COMMISSION,
            calculation_type=FeeCalculationType.PERCENTAGE,
            rate_bps=1300,
            imported_at=later,
            sequence=41,
        ),
        _rule(
            FeeChargeType.COMMISSION,
            calculation_type=FeeCalculationType.PERCENTAGE,
            rate_bps=1200,
            category_key="phones",
            imported_at=datetime(2026, 8, 29, 12, 0, tzinfo=UTC),
            sequence=42,
        ),
    )

    exact = schedule.select_rules(10000, (FeeChargeType.COMMISSION,))[0]
    global_only = FeeSchedule(
        marketplace=schedule.marketplace,
        country_code=schedule.country_code,
        category_key="beauty",
        currency=schedule.currency,
        as_of=schedule.as_of,
        rules=schedule.rules,
    ).select_rules(10000, (FeeChargeType.COMMISSION,))[0]

    assert exact.rate_bps == 1200
    assert global_only.rate_bps == 1300


def test_database_schedule_loader_resolves_effective_source_versions(
    tmp_path: Path, session: Session
) -> None:
    initial_path = tmp_path / "initial.csv"
    initial_path.write_text(FEE_CSV_HEADER + STANDARD_FEE_ROWS)
    future_path = tmp_path / "future.csv"
    future_path.write_text(
        FEE_CSV_HEADER + "*,All,commission,percentage,13,,,0,,2026-10-01,,Revised\n"
    )
    metadata = FeeImportMetadata(
        source_reference="fixture://initial",
        imported_by="test-admin",
    )
    import_fee_rules(
        session,
        load_fee_rule_csv(initial_path),
        metadata,
        apply=True,
        imported_at=IMPORTED_AT,
    )
    import_fee_rules(
        session,
        load_fee_rule_csv(future_path),
        FeeImportMetadata(
            source_reference="fixture://revised",
            imported_by="test-admin",
        ),
        apply=True,
        imported_at=datetime(2026, 9, 15, tzinfo=UTC),
    )
    session.commit()

    september = load_fee_schedule(
        session,
        marketplace="JUMIA_KE",
        country_code="ke",
        category_key="Phones",
        currency="kes",
        as_of=date(2026, 9, 30),
    )
    october = load_fee_schedule(
        session,
        marketplace="jumia_ke",
        country_code="KE",
        category_key="phones",
        currency="KES",
        as_of=date(2026, 10, 1),
    )

    september_result = calculate_margin(
        september,
        listing_price_minor=10000,
        landed_cost_minor=0,
        risk=RiskScenario(0, 0),
    )
    october_result = calculate_margin(
        october,
        listing_price_minor=10000,
        landed_cost_minor=0,
        risk=RiskScenario(0, 0),
    )
    assert september_result.marketplace_fee_minor == 4500
    assert october_result.marketplace_fee_minor == 4800
    commission = next(
        fee for fee in october_result.applied_fees if fee.charge_type is FeeChargeType.COMMISSION
    )
    assert commission.source_reference == "fixture://revised"
    assert commission.minimum_price_minor == 0
    assert commission.maximum_price_minor is None


def test_price_scenario_cli_uses_imported_rules(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database_path = tmp_path / "pricing.sqlite3"
    database_url = f"sqlite+pysqlite:///{database_path}"
    fee_path = tmp_path / "schedule.csv"
    fee_path.write_text(FEE_CSV_HEADER + STANDARD_FEE_ROWS)
    setup_engine = create_engine(database_url)
    Base.metadata.create_all(setup_engine)
    with Session(setup_engine) as session:
        import_fee_rules(
            session,
            load_fee_rule_csv(fee_path),
            FeeImportMetadata(
                source_reference="fixture://cli-schedule",
                imported_by="test-admin",
            ),
            apply=True,
            imported_at=IMPORTED_AT,
        )
        session.commit()
    setup_engine.dispose()

    def return_engine(database_url: str | None = None) -> Engine:
        del database_url
        return create_engine(f"sqlite+pysqlite:///{database_path}")

    monkeypatch.setattr(cli_module, "build_engine", return_engine)
    monkeypatch.setattr(
        cli_module,
        "get_settings",
        lambda: CrawlerSettings(database_url=database_url),
    )

    result = CliRunner().invoke(
        app,
        [
            "calculate-price-scenario",
            "phones",
            "--market-price-minor",
            "10000",
            "--landed-cost-minor",
            "4000",
            "--target-margin-bps",
            "2000",
            "--as-of",
            "2026-09-01",
        ],
    )

    assert result.exit_code == 0
    payload = json.loads(result.stdout)
    assert payload["at_market_price"]["profit_minor"] == 1500
    assert payload["required_listing_price"]["listing_price_minor"] == 10714
    assert payload["maximum_buying_cost"]["maximum_landed_cost_minor"] == 3500
    assert payload["risk"] == {
        "cancellation_allowance_bps": 0,
        "return_allowance_bps": 0,
    }


def test_missing_or_incompatible_fee_data_fails_closed() -> None:
    missing = _schedule(_standard_rules()[0])
    wrong_currency_rules = list(_standard_rules())
    wrong_currency_rules[1] = _rule(
        FeeChargeType.SHIPPING_CONTRIBUTION,
        calculation_type=FeeCalculationType.FIXED,
        amount_minor=2000,
        currency="USD",
        sequence=50,
    )

    with pytest.raises(FeeDataUnavailableError, match="shipping_contribution"):
        calculate_margin(
            missing,
            listing_price_minor=10000,
            landed_cost_minor=1000,
            risk=RiskScenario(0, 0),
        )
    with pytest.raises(FeeDataUnavailableError, match="does not match"):
        calculate_margin(
            _schedule(*wrong_currency_rules),
            listing_price_minor=10000,
            landed_cost_minor=1000,
            risk=RiskScenario(0, 0),
        )


@pytest.mark.parametrize(
    ("return_bps", "cancel_bps"),
    [(-1, 0), (0, -1), (10001, 0), (0, 10001), (6000, 5000)],
)
def test_risk_scenario_rejects_impossible_allowances(return_bps: int, cancel_bps: int) -> None:
    with pytest.raises(PricingCalculationError):
        RiskScenario(return_bps, cancel_bps)


@settings(max_examples=75, deadline=None)
@given(
    price=st.integers(min_value=1, max_value=2_000_000),
    landed=st.integers(min_value=0, max_value=1_000_000),
    additional=st.integers(min_value=0, max_value=100_000),
    return_bps=st.integers(min_value=0, max_value=1500),
    cancel_bps=st.integers(min_value=0, max_value=500),
)
def test_margin_breakdown_always_reconciles(
    price: int,
    landed: int,
    additional: int,
    return_bps: int,
    cancel_bps: int,
) -> None:
    result = calculate_margin(
        _schedule(),
        listing_price_minor=price,
        landed_cost_minor=landed,
        additional_cost_minor=additional,
        risk=RiskScenario(return_bps, cancel_bps),
    )

    assert result.total_cost_minor >= landed + additional
    assert result.total_cost_minor + result.profit_minor == price
    assert sum(fee.amount_minor for fee in result.applied_fees) == result.marketplace_fee_minor


@settings(max_examples=75, deadline=None)
@given(
    landed=st.integers(min_value=0, max_value=1_000_000),
    additional=st.integers(min_value=0, max_value=100_000),
    target_bps=st.integers(min_value=0, max_value=7000),
    return_bps=st.integers(min_value=0, max_value=1000),
    cancel_bps=st.integers(min_value=0, max_value=500),
)
def test_required_price_is_the_lowest_price_meeting_the_target(
    landed: int,
    additional: int,
    target_bps: int,
    return_bps: int,
    cancel_bps: int,
) -> None:
    schedule = _schedule()
    risk = RiskScenario(return_bps, cancel_bps)

    result = required_listing_price(
        schedule,
        landed_cost_minor=landed,
        additional_cost_minor=additional,
        target_margin_bps=target_bps,
        risk=risk,
    )

    assert result.profit_minor * BASIS_POINTS >= result.listing_price_minor * target_bps
    if result.listing_price_minor > 1:
        previous = calculate_margin(
            schedule,
            listing_price_minor=result.listing_price_minor - 1,
            landed_cost_minor=landed,
            additional_cost_minor=additional,
            risk=risk,
        )
        assert previous.profit_minor * BASIS_POINTS < previous.listing_price_minor * target_bps


@settings(max_examples=75, deadline=None)
@given(
    price=st.integers(min_value=4000, max_value=2_000_000),
    additional=st.integers(min_value=0, max_value=1000),
    target_bps=st.integers(min_value=0, max_value=6000),
    return_bps=st.integers(min_value=0, max_value=1000),
    cancel_bps=st.integers(min_value=0, max_value=500),
)
def test_maximum_buy_cost_never_overstates_the_target(
    price: int,
    additional: int,
    target_bps: int,
    return_bps: int,
    cancel_bps: int,
) -> None:
    schedule = _schedule()
    risk = RiskScenario(return_bps, cancel_bps)
    result = maximum_buying_cost(
        schedule,
        listing_price_minor=price,
        additional_cost_minor=additional,
        target_margin_bps=target_bps,
        risk=risk,
    )

    if result.feasible:
        assert result.breakdown.profit_minor * BASIS_POINTS >= price * target_bps
        one_more = calculate_margin(
            schedule,
            listing_price_minor=price,
            landed_cost_minor=result.maximum_landed_cost_minor + 1,
            additional_cost_minor=additional,
            risk=risk,
        )
        assert one_more.profit_minor * BASIS_POINTS < price * target_bps
    else:
        assert result.maximum_landed_cost_minor == 0
