from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from jumia_scraper.config import CrawlerSettings, get_settings


def build_engine(database_url: str | None = None) -> Engine:
    url = database_url or get_settings().resolved_database_url
    return create_engine(url, pool_pre_ping=True)


def build_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, expire_on_commit=False)


@contextmanager
def session_scope(settings: CrawlerSettings | None = None) -> Generator[Session]:
    engine = build_engine((settings or get_settings()).resolved_database_url)
    factory = build_session_factory(engine)
    try:
        with factory.begin() as session:
            yield session
    finally:
        engine.dispose()
