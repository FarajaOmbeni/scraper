from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import jumia_scraper.cli as cli_module
import pytest
from jumia_scraper.cli import app
from jumia_scraper.config import CrawlerSettings
from jumia_scraper.fees import (
    FeeImportMetadata,
    FeeRuleImportError,
    import_fee_rules,
    load_fee_rule_csv,
)
from jumia_scraper.models import (
    Base,
    FeeCalculationType,
    FeeChargeType,
    FeeImportBatch,
    FeeRule,
    ImmutableObservationError,
)
from sqlalchemy import Engine, create_engine, select
from sqlalchemy.orm import Session
from typer.testing import CliRunner

CSV_HEADER = (
    "category_key,category_name,charge_type,calculation_type,rate_percent,amount_minor,"
    "currency,minimum_price_minor,maximum_price_minor,effective_from,effective_to,notes\n"
)
VALID_ROWS = (
    "phones,Phones,commission,percentage,12.50,,,0,,2026-09-01,,Published commission\n"
    "*,All categories,order_processing,fixed,,1500,KES,0,100000,2026-09-01,,Lower tier\n"
    "*,All categories,order_processing,fixed,,2500,KES,100000,,2026-09-01,,Upper tier\n"
)


def _write_csv(tmp_path: Path, rows: str = VALID_ROWS, *, name: str = "fees.csv") -> Path:
    path = tmp_path / name
    path.write_text(CSV_HEADER + rows)
    return path


def _metadata() -> FeeImportMetadata:
    return FeeImportMetadata(
        marketplace="JUMIA_KE",
        country_code="ke",
        source_reference="https://vendor.example.test/fees/2026-09",
        imported_by="admin@example.test",
    )


def test_loads_and_normalizes_versioned_fee_rules(tmp_path: Path) -> None:
    loaded = load_fee_rule_csv(_write_csv(tmp_path))

    assert len(loaded.rows) == 3
    assert len(loaded.source_sha256) == 64
    assert loaded.rows[0].category_key == "phones"
    assert loaded.rows[0].charge_type is FeeChargeType.COMMISSION
    assert loaded.rows[0].calculation_type is FeeCalculationType.PERCENTAGE
    assert loaded.rows[0].rate_bps == 1250
    assert loaded.rows[1].currency == "KES"
    assert loaded.rows[2].minimum_price_minor == 100_000
    assert _metadata().marketplace == "jumia_ke"
    assert _metadata().country_code == "KE"


@pytest.mark.parametrize(
    ("rows", "message"),
    [
        (
            "phones,Phones,commission,percentage,12.345,,,0,,2026-09-01,,Too precise\n",
            "at most two decimal places",
        ),
        (
            "phones,Phones,commission,percentage,10,100,KES,0,,2026-09-01,,Mixed\n",
            "cannot define amount_minor",
        ),
        (
            "phones,Phones,packaging,fixed,,,,0,,2026-09-01,,Missing amount\n",
            "require a non-negative amount_minor",
        ),
        (
            "phones,Phones,packaging,fixed,,100,KE,0,,2026-09-01,,Bad currency\n",
            "currency must be a three-letter ISO code",
        ),
        (
            "phones,Phones,packaging,fixed,,100,KES,100,100,2026-09-01,,Bad bracket\n",
            "maximum_price_minor must be greater",
        ),
        (
            "phones,Phones,packaging,fixed,,100,KES,0,,2026-09-01,2026-09-01,Bad date\n",
            "effective_to must be later",
        ),
    ],
)
def test_rejects_invalid_fee_value_shapes(tmp_path: Path, rows: str, message: str) -> None:
    with pytest.raises(FeeRuleImportError, match=message):
        load_fee_rule_csv(_write_csv(tmp_path, rows))


def test_rejects_ambiguous_overlapping_rules(tmp_path: Path) -> None:
    rows = (
        "phones,Phones,commission,percentage,10,,,0,,2026-01-01,2027-01-01,First\n"
        "phones,Phones,commission,percentage,12,,,0,,2026-06-01,,Overlap\n"
    )

    with pytest.raises(FeeRuleImportError, match="overlapping fee rules"):
        load_fee_rule_csv(_write_csv(tmp_path, rows))


@pytest.mark.parametrize(
    ("content", "message"),
    [
        ("", "header row"),
        (CSV_HEADER, "contains no rules"),
        ("category_key,unknown\nphones,value\n", "unknown columns"),
        ("category_key\nphones\n", "missing required columns"),
        (
            "category_key,category_key\nphones,phones\n",
            "duplicate headers",
        ),
        (
            CSV_HEADER + VALID_ROWS.splitlines(keepends=True)[0].rstrip("\n") + ",extra\n",
            "too many",
        ),
    ],
)
def test_rejects_malformed_csv_documents(tmp_path: Path, content: str, message: str) -> None:
    path = tmp_path / "bad.csv"
    path.write_text(content)

    with pytest.raises(FeeRuleImportError, match=message):
        load_fee_rule_csv(path)


def test_rejects_non_utf8_fee_document(tmp_path: Path) -> None:
    path = tmp_path / "binary.csv"
    path.write_bytes(b"\xff\xfe\x00")

    with pytest.raises(FeeRuleImportError, match="UTF-8"):
        load_fee_rule_csv(path)


def test_dry_run_then_atomic_import_and_idempotent_retry(tmp_path: Path, session: Session) -> None:
    loaded = load_fee_rule_csv(_write_csv(tmp_path))
    metadata = _metadata()

    preview = import_fee_rules(session, loaded, metadata)

    assert preview.valid_rule_count == 3
    assert preview.applied is False
    assert preview.batch_id is None
    assert session.scalar(select(FeeImportBatch)) is None

    applied = import_fee_rules(
        session,
        loaded,
        metadata,
        apply=True,
        imported_at=datetime(2026, 8, 27, 18, 0, tzinfo=UTC),
    )
    session.commit()

    assert applied.applied is True
    assert applied.created is True
    assert applied.batch_id is not None
    assert len(session.scalars(select(FeeRule)).all()) == 3
    batch = session.scalar(select(FeeImportBatch))
    assert batch is not None
    assert batch.source_reference == metadata.source_reference
    assert batch.row_count == 3

    retried = import_fee_rules(session, loaded, metadata, apply=True)

    assert retried.created is False
    assert retried.batch_id == applied.batch_id
    assert len(session.scalars(select(FeeImportBatch)).all()) == 1


def test_new_source_batch_can_supersede_an_earlier_schedule(
    tmp_path: Path, session: Session
) -> None:
    original = load_fee_rule_csv(_write_csv(tmp_path, name="first.csv"))
    import_fee_rules(session, original, _metadata(), apply=True)
    session.commit()
    changed_rows = VALID_ROWS.replace("12.50", "13.00").replace(
        "Published commission", "Revised source"
    )
    changed = load_fee_rule_csv(_write_csv(tmp_path, changed_rows, name="second.csv"))

    result = import_fee_rules(session, changed, _metadata(), apply=True)
    session.commit()

    assert result.created is True
    assert len(session.scalars(select(FeeImportBatch)).all()) == 2
    commission_rates = [
        rate
        for rate in session.scalars(
            select(FeeRule.rate_bps).where(FeeRule.charge_type == FeeChargeType.COMMISSION)
        ).all()
        if rate is not None
    ]
    assert sorted(commission_rates) == [1250, 1300]


def test_fee_schedule_rows_are_immutable(tmp_path: Path, session: Session) -> None:
    loaded = load_fee_rule_csv(_write_csv(tmp_path))
    import_fee_rules(session, loaded, _metadata(), apply=True)
    session.commit()
    rule = session.scalar(select(FeeRule))
    assert rule is not None

    rule.notes = "silent correction"
    with pytest.raises(ImmutableObservationError, match="import a new effective version"):
        session.commit()
    session.rollback()


def test_admin_cli_defaults_to_dry_run_and_requires_apply(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database_path = tmp_path / "fees.sqlite3"
    database_url = f"sqlite+pysqlite:///{database_path}"
    setup_engine = create_engine(database_url)
    Base.metadata.create_all(setup_engine)
    setup_engine.dispose()
    fee_file = _write_csv(tmp_path)

    def return_engine(database_url: str | None = None) -> Engine:
        del database_url
        return create_engine(f"sqlite+pysqlite:///{database_path}")

    monkeypatch.setattr(cli_module, "build_engine", return_engine)
    monkeypatch.setattr(
        cli_module,
        "get_settings",
        lambda: CrawlerSettings(database_url=database_url),
    )
    arguments = [
        "import-fee-rules",
        str(fee_file),
        "--source-reference",
        "https://vendor.example.test/fees/2026-09",
        "--imported-by",
        "admin@example.test",
    ]

    preview = CliRunner().invoke(app, arguments)

    assert preview.exit_code == 0
    assert json.loads(preview.stdout)["applied"] is False
    check_engine = create_engine(database_url)
    with Session(check_engine) as session:
        assert session.scalar(select(FeeImportBatch)) is None
    check_engine.dispose()

    applied = CliRunner().invoke(app, [*arguments, "--apply"])

    assert applied.exit_code == 0
    payload = json.loads(applied.stdout)
    assert payload["applied"] is True
    assert payload["created"] is True
    check_engine = create_engine(database_url)
    with Session(check_engine) as session:
        assert len(session.scalars(select(FeeRule)).all()) == 3
    check_engine.dispose()
