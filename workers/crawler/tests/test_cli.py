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
