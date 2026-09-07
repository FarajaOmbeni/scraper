from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import jumia_scraper.cli as cli_module
import pytest
from jumia_scraper.cli import app
from jumia_scraper.config import CrawlerSettings
from jumia_scraper.features import FeatureGenerationResult
from jumia_scraper.jumia_api import (
    JumiaCapabilityAuditResult,
    JumiaCapabilityCheck,
    JumiaConnectionResult,
)
from jumia_scraper.models import (
    Base,
    CrawlHealthReport,
    CrawlHealthStatus,
    CrawlRun,
    DataQualityReport,
)
from jumia_scraper.runner import ScheduledCrawlResult
from jumia_scraper.scoring import ScoreBacktestResult, ScoreGenerationResult
from pydantic import SecretStr
from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session
from typer.testing import CliRunner

FIXTURES = Path(__file__).parent / "fixtures"


def test_parse_fixture_command_outputs_normalized_json() -> None:
    result = CliRunner().invoke(app, ["parse-fixture", str(FIXTURES / "jumia_product.html")])

    assert result.exit_code == 0
    payload = json.loads(result.stdout)
    assert payload["source_listing_id"] == "ACME-SPK-001"
    assert payload["price_minor"] == 149_900


def test_generate_features_backfills_observed_dates_and_reports_maturity(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    processed_dates = [date(2026, 8, 27), date(2026, 8, 28)]

    def return_engine(_url: str | None = None) -> Engine:
        return engine

    def observed_dates(_session: Session, *, as_of: date, backfill_days: int) -> list[date]:
        return processed_dates if as_of == date(2026, 8, 28) and backfill_days == 2 else []

    monkeypatch.setattr(cli_module, "build_engine", return_engine)
    monkeypatch.setattr(cli_module, "get_settings", CrawlerSettings)
    monkeypatch.setattr(cli_module, "observed_feature_dates", observed_dates)

    def generate(_session: Session, *, feature_date: date) -> FeatureGenerationResult:
        return FeatureGenerationResult(
            feature_date=feature_date,
            eligible_listing_count=2,
            inserted_snapshot_count=2,
            unchanged_snapshot_count=0,
            listing_window_count=8,
            rank_window_count=4,
            insufficient_history_count=2,
        )

    monkeypatch.setattr(cli_module, "generate_features_for_date", generate)

    result = CliRunner().invoke(
        app,
        ["generate-features", "--as-of", "2026-08-28", "--backfill-days", "2"],
    )

    assert result.exit_code == 0
    payload = json.loads(result.stdout)
    assert payload["observed_dates_processed"] == 2
    assert payload["inserted_snapshot_count"] == 4
    assert payload["listing_window_count"] == 16
    assert payload["rank_window_count"] == 8
    assert payload["insufficient_history_count"] == 4
    assert payload["algorithm_version"] == "rolling-features-v1"
    engine.dispose()


def test_generate_scores_backfills_feature_dates_and_reports_publishability(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    processed_dates = [date(2026, 9, 9), date(2026, 9, 10)]

    def return_engine(_url: str | None = None) -> Engine:
        return engine

    def score_dates(_session: Session, *, as_of: date, backfill_days: int) -> list[date]:
        return processed_dates if as_of == date(2026, 9, 10) and backfill_days == 2 else []

    monkeypatch.setattr(cli_module, "build_engine", return_engine)
    monkeypatch.setattr(cli_module, "get_settings", CrawlerSettings)
    monkeypatch.setattr(cli_module, "observed_score_dates", score_dates)

    def generate(_session: Session, *, score_date: date, **_: int) -> ScoreGenerationResult:
        return ScoreGenerationResult(
            score_date=score_date,
            eligible_listing_count=3,
            inserted_score_count=3,
            unchanged_score_count=0,
            publishable_score_count=2,
            insufficient_history_count=1,
            missing_margin_count=1,
        )

    monkeypatch.setattr(cli_module, "generate_scores_for_date", generate)

    result = CliRunner().invoke(
        app,
        ["generate-scores", "--as-of", "2026-09-10", "--backfill-days", "2"],
    )

    assert result.exit_code == 0
    payload = json.loads(result.stdout)
    assert payload["feature_dates_processed"] == 2
    assert payload["inserted_score_count"] == 6
    assert payload["publishable_score_count"] == 4
    assert payload["insufficient_history_count"] == 2
    assert payload["missing_margin_count"] == 2
    assert payload["algorithm_version"] == "opportunity-score-v1"
    engine.dispose()


def test_backtest_scores_command_outputs_traceable_window(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")

    def return_engine(_url: str | None = None) -> Engine:
        return engine

    def backtest(_session: Session, *, cohort_date: date, horizon_days: int) -> ScoreBacktestResult:
        return ScoreBacktestResult(
            algorithm_version="opportunity-score-v1",
            cohort_date=cohort_date,
            outcome_date=cohort_date + timedelta(days=horizon_days),
            horizon_days=horizon_days,
            scored_listing_count=20,
            outcome_listing_count=18,
            top_group_count=5,
            overall_average_review_growth=1.0,
            top_average_review_growth=2.0,
            overall_average_rank_improvement=None,
            top_average_rank_improvement=None,
            warnings=(),
        )

    monkeypatch.setattr(cli_module, "build_engine", return_engine)
    monkeypatch.setattr(cli_module, "get_settings", CrawlerSettings)
    monkeypatch.setattr(cli_module, "backtest_scores", backtest)

    result = CliRunner().invoke(
        app,
        ["backtest-scores", "--cohort-date", "2026-09-01", "--horizon-days", "7"],
    )

    assert result.exit_code == 0
    payload = json.loads(result.stdout)
    assert payload["cohort_date"] == "2026-09-01"
    assert payload["outcome_date"] == "2026-09-08"
    assert payload["top_average_review_growth"] == 2.0
    engine.dispose()


def test_live_config_command_fails_closed_by_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        cli_module,
        "get_settings",
        lambda: CrawlerSettings(
            crawler_contact="",
            crawler_live_fetch_enabled=False,
        ),
    )
    result = CliRunner().invoke(app, ["show-live-config"])

    assert result.exit_code != 0
    assert isinstance(result.exception, RuntimeError)


def test_check_jumia_connection_outputs_no_secrets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = CrawlerSettings(
        jumia_api_client_id="client-id",
        jumia_api_client_secret=SecretStr("client-secret"),
        jumia_api_refresh_token=SecretStr("refresh-secret"),
        jumia_api_refresh_token_file=tmp_path / "refresh_token",
    )

    class FakeJumiaApiClient:
        def __init__(self, **kwargs: object) -> None:
            assert kwargs["client_id"] == "client-id"
            assert kwargs["client_secret"] == "client-secret"
            assert kwargs["refresh_token"] == "refresh-secret"

        def check_connection(self, *, refresh_token_path: Path) -> JumiaConnectionResult:
            assert refresh_token_path == tmp_path / "refresh_token"
            return JumiaConnectionResult(
                authenticated=True,
                shop_count=1,
                business_client_codes=("jumia-ke",),
                active_country_codes=("KE",),
                kenya_available=True,
                token_expires_in_seconds=43_200,
                refresh_token_persisted=True,
            )

    monkeypatch.setattr(cli_module, "get_settings", lambda: settings)
    monkeypatch.setattr(cli_module, "JumiaApiClient", FakeJumiaApiClient)

    result = CliRunner().invoke(app, ["check-jumia-connection"])

    assert result.exit_code == 0
    assert json.loads(result.stdout) == {
        "active_country_codes": ["KE"],
        "authenticated": True,
        "business_client_codes": ["jumia-ke"],
        "kenya_available": True,
        "refresh_token_persisted": True,
        "shop_count": 1,
        "token_expires_in_seconds": 43_200,
    }
    assert "client-secret" not in result.stdout
    assert "refresh-secret" not in result.stdout


def test_check_jumia_connection_fails_before_network_without_credentials(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = CrawlerSettings(
        jumia_api_refresh_token=SecretStr(""),
        jumia_api_refresh_token_file=tmp_path / "missing",
    )
    monkeypatch.setattr(cli_module, "get_settings", lambda: settings)

    result = CliRunner().invoke(app, ["check-jumia-connection"])

    assert result.exit_code == 2
    assert "JUMIA_API_REFRESH_TOKEN" in result.output


def test_audit_jumia_capabilities_reports_safe_statuses(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = CrawlerSettings(
        jumia_api_client_id="client-id",
        jumia_api_refresh_token=SecretStr("refresh-secret"),
        jumia_api_refresh_token_file=tmp_path / "refresh_token",
    )

    class FakeJumiaApiClient:
        def __init__(self, **kwargs: object) -> None:
            assert kwargs["refresh_token"] == "refresh-secret"

        def audit_read_capabilities(
            self, *, refresh_token_path: Path
        ) -> JumiaCapabilityAuditResult:
            assert refresh_token_path == tmp_path / "refresh_token"
            return JumiaCapabilityAuditResult(
                authenticated=True,
                all_read_capabilities_available=False,
                refresh_token_persisted=True,
                checks=(
                    JumiaCapabilityCheck(
                        capability="order_read",
                        endpoint="/orders",
                        status="forbidden",
                        http_status=403,
                        response_shape_valid=False,
                    ),
                ),
            )

    monkeypatch.setattr(cli_module, "get_settings", lambda: settings)
    monkeypatch.setattr(cli_module, "JumiaApiClient", FakeJumiaApiClient)

    result = CliRunner().invoke(app, ["audit-jumia-capabilities"])

    assert result.exit_code == 3
    payload = json.loads(result.stdout)
    assert payload["authenticated"] is True
    assert payload["checks"][0] == {
        "capability": "order_read",
        "endpoint": "/orders",
        "http_status": 403,
        "response_shape_valid": False,
        "status": "forbidden",
    }
    assert "refresh-secret" not in result.stdout


def test_validate_url_file_accepts_reviewed_product_urls(tmp_path: Path) -> None:
    url_file = tmp_path / "reviewed.txt"
    url_file.write_text(
        "# reviewed\n"
        "https://www.jumia.co.ke/first-product-1001.html\n"
        "https://www.jumia.co.ke/second-product-mpg1002.html\n"
    )

    result = CliRunner().invoke(app, ["validate-url-file", str(url_file)])

    assert result.exit_code == 0
    assert json.loads(result.stdout) == {"valid_urls": 2}


def test_validate_url_file_rejects_disallowed_urls(tmp_path: Path) -> None:
    url_file = tmp_path / "invalid.txt"
    url_file.write_text("https://www.jumia.co.ke/search-product-1001.html?q=phone\n")

    result = CliRunner().invoke(app, ["validate-url-file", str(url_file)])

    assert result.exit_code != 0
    assert "invalid or disallowed" in result.output


def test_run_scheduled_uses_configured_seed_and_outputs_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    now = datetime(2026, 8, 27, 3, 0, tzinfo=UTC)
    settings = CrawlerSettings(
        crawler_contact="crawl@example.test",
        crawler_live_fetch_enabled=True,
        crawler_seed_uri="s3://crawler-data/seeds/reviewed.txt",
    )

    def run_once(
        received_settings: CrawlerSettings, *, seed_uri: str, migrate: bool
    ) -> ScheduledCrawlResult:
        assert received_settings is settings
        assert seed_uri == settings.crawler_seed_uri
        assert migrate is False
        return ScheduledCrawlResult(
            run_id="80c95ba3-2fb4-4d9c-b3ed-ff67e4fd999c",
            status="healthy",
            target_count=12,
            created_at=now,
        )

    monkeypatch.setattr(cli_module, "get_settings", lambda: settings)
    monkeypatch.setattr(cli_module, "run_scheduled_crawl", run_once)

    result = CliRunner().invoke(app, ["run-scheduled", "--skip-migrate"])

    assert result.exit_code == 0
    assert json.loads(result.stdout) == {
        "created_at": "2026-08-27T03:00:00+00:00",
        "run_id": "80c95ba3-2fb4-4d9c-b3ed-ff67e4fd999c",
        "status": "healthy",
        "target_count": 12,
    }


def test_show_crawl_health_outputs_recent_reports(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database_url = f"sqlite+pysqlite:///{tmp_path / 'health.sqlite3'}"
    engine: Engine = create_engine(database_url)
    Base.metadata.create_all(engine)
    now = datetime(2026, 8, 27, 12, 0, tzinfo=UTC)
    with Session(engine) as session:
        run = CrawlRun(
            source="jumia_ke",
            run_type="daily",
            scheduled_for=now,
            parser_version="jumia-jsonld-v1",
        )
        session.add(run)
        session.flush()
        session.add(
            CrawlHealthReport(
                crawl_run_id=run.id,
                source="jumia_ke",
                run_type="daily",
                status=CrawlHealthStatus.HEALTHY,
                algorithm_version="crawl-health-v1",
                metrics={"coverage_rate": 1.0},
                reasons=[],
                created_at=now,
            )
        )
        session.commit()

    def return_engine(database_url: str | None = None) -> Engine:
        del database_url
        return engine

    monkeypatch.setattr(cli_module, "build_engine", return_engine)
    monkeypatch.setattr(
        cli_module,
        "get_settings",
        lambda: CrawlerSettings(database_url=database_url),
    )

    result = CliRunner().invoke(app, ["show-crawl-health", "--limit", "1"])

    assert result.exit_code == 0
    payload = json.loads(result.stdout)
    assert payload[0]["status"] == "healthy"
    assert payload[0]["metrics"] == {"coverage_rate": 1.0}


def test_generate_and_show_data_quality_commands(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database_url = f"sqlite+pysqlite:///{tmp_path / 'quality.sqlite3'}"
    engine: Engine = create_engine(database_url)
    Base.metadata.create_all(engine)
    summary_path = tmp_path / "github-summary.md"

    def return_engine(database_url: str | None = None) -> Engine:
        del database_url
        return engine

    monkeypatch.setattr(cli_module, "build_engine", return_engine)
    monkeypatch.setattr(
        cli_module,
        "get_settings",
        lambda: CrawlerSettings(database_url=database_url),
    )
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary_path))

    generated = CliRunner().invoke(
        app,
        ["generate-data-quality", "--window-days", "3", "--github-summary"],
    )

    assert generated.exit_code == 0
    generated_payload = json.loads(generated.stdout)
    assert generated_payload["status"] == "degraded"
    assert generated_payload["metrics"]["planned_target_count"] == 0
    assert "Daily data quality" in summary_path.read_text()

    shown = CliRunner().invoke(app, ["show-data-quality", "--limit", "1"])

    assert shown.exit_code == 0
    shown_payload = json.loads(shown.stdout)
    assert shown_payload[0]["id"] == generated_payload["id"]
    with Session(engine) as session:
        assert session.query(DataQualityReport).count() == 1
    engine.dispose()
