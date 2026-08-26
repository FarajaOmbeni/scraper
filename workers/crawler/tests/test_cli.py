from __future__ import annotations

import json
from pathlib import Path

import jumia_scraper.cli as cli_module
import pytest
from jumia_scraper.cli import app
from jumia_scraper.config import CrawlerSettings
from typer.testing import CliRunner

FIXTURES = Path(__file__).parent / "fixtures"


def test_parse_fixture_command_outputs_normalized_json() -> None:
    result = CliRunner().invoke(app, ["parse-fixture", str(FIXTURES / "jumia_product.html")])

    assert result.exit_code == 0
    payload = json.loads(result.stdout)
    assert payload["source_listing_id"] == "ACME-SPK-001"
    assert payload["price_minor"] == 149_900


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
