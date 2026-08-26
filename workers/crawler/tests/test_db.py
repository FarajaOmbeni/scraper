from __future__ import annotations

from jumia_scraper.config import CrawlerSettings
from jumia_scraper.db import build_engine, build_session_factory, session_scope
from sqlalchemy import create_engine, text


def test_engine_and_session_factory_execute_query() -> None:
    engine = build_engine("sqlite+pysqlite:///:memory:")
    factory = build_session_factory(engine)

    with factory() as session:
        assert session.scalar(text("select 1")) == 1

    engine.dispose()


def test_session_scope_uses_supplied_settings() -> None:
    settings = CrawlerSettings(database_url="sqlite+pysqlite:///:memory:")

    with session_scope(settings) as session:
        assert session.scalar(text("select 1")) == 1


def test_build_session_factory_uses_existing_engine() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    factory = build_session_factory(engine)

    assert factory.kw["bind"] is engine
    engine.dispose()
