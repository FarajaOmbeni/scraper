from __future__ import annotations

import os
import uuid
from datetime import UTC, datetime
from pathlib import Path

import pytest
from jumia_scraper.models import (
    ArtifactRetentionClass,
    ArtifactRetentionReason,
    CrawlHealthReport,
    CrawlHealthStatus,
    CrawlRun,
    ListingObservation,
    RawArtifact,
)
from jumia_scraper.parser import parse_jumia_product
from jumia_scraper.persistence import persist_observation
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

FIXTURES = Path(__file__).parent / "fixtures"
TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL")


@pytest.mark.postgres
@pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL is not configured")
def test_partitioned_table_and_database_immutability_trigger() -> None:
    assert TEST_DATABASE_URL is not None
    engine = create_engine(TEST_DATABASE_URL)
    observed_at = datetime.now(UTC)

    with Session(engine) as session:
        partition_strategy = session.scalar(
            text(
                "SELECT partstrat FROM pg_partitioned_table "
                "WHERE partrelid = 'listing_observations'::regclass"
            )
        )
        assert partition_strategy == "r"

        run = CrawlRun(
            source="jumia_ke",
            run_type="postgres-smoke",
            scheduled_for=observed_at,
            parser_version="jumia-jsonld-v1",
        )
        session.add(run)
        session.flush()
        parsed = parse_jumia_product(
            (FIXTURES / "jumia_product.html").read_bytes(),
            "https://www.jumia.co.ke/product.html",
            observed_at=observed_at,
        ).model_copy(update={"source_listing_id": f"PG-SMOKE-{run.id}"})
        result = persist_observation(session, parsed, run)
        session.commit()

        count = session.scalar(select(func.count()).select_from(ListingObservation))
        assert count is not None
        assert count >= 1
        with pytest.raises(DBAPIError, match="append-only"):
            session.execute(
                text(
                    "UPDATE listing_observations SET price_minor = 1 "
                    "WHERE id = :id AND observation_date = :observation_date"
                ),
                {"id": result.observation_id, "observation_date": observed_at.date()},
            )
            session.commit()
        session.rollback()

        artifact = RawArtifact(
            crawl_run_id=run.id,
            source="jumia_ke",
            requested_url="https://www.jumia.co.ke/postgres-artifact-smoke.html",
            response_url="https://www.jumia.co.ke/postgres-artifact-smoke.html",
            url_sha256="a" * 64,
            storage_backend="test",
            storage_key=f"tests/{uuid.uuid4()}.html.gz",
            content_type="text/html",
            content_encoding="gzip",
            http_status=200,
            response_headers={"content-type": "text/html"},
            content_sha256=uuid.uuid4().hex * 2,
            uncompressed_size=100,
            compressed_size=50,
            parser_version="jumia-jsonld-v1",
            retention_class=ArtifactRetentionClass.STANDARD,
            retention_reason=ArtifactRetentionReason.NORMAL_SAMPLE,
            fetched_at=observed_at,
        )
        session.add(artifact)
        session.commit()

        with pytest.raises(DBAPIError, match="append-only"):
            session.execute(
                text("UPDATE raw_artifacts SET compressed_size = 1 WHERE id = :id"),
                {"id": artifact.id},
            )
            session.commit()
        session.rollback()

        health_report = CrawlHealthReport(
            crawl_run_id=run.id,
            source="jumia_ke",
            run_type="postgres-smoke",
            status=CrawlHealthStatus.HEALTHY,
            algorithm_version="crawl-health-v1",
            metrics={"coverage_rate": 1.0},
            reasons=[],
        )
        session.add(health_report)
        session.commit()

        with pytest.raises(DBAPIError, match="append-only"):
            session.execute(
                text("UPDATE crawl_health_reports SET status = 'CRITICAL' WHERE id = :id"),
                {"id": health_report.id},
            )
            session.commit()
        session.rollback()
    engine.dispose()


TENANT_TABLES = {
    "app_tenants",
    "tenant_members",
    "tenant_category_preferences",
    "saved_opportunities",
    "listing_projects",
    "listing_image_assets",
    "listing_drafts",
}


@pytest.mark.postgres
@pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL is not configured")
def test_public_tables_are_closed_to_the_data_api() -> None:
    """Every public table has RLS; crawler tables grant nothing to the Supabase API roles."""
    assert TEST_DATABASE_URL is not None
    engine = create_engine(TEST_DATABASE_URL)
    with engine.connect() as connection:
        rows = connection.execute(
            text(
                "SELECT c.relname, c.relrowsecurity FROM pg_class c "
                "JOIN pg_namespace n ON n.oid = c.relnamespace "
                "WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p')"
            )
        ).all()
        assert rows
        assert [name for name, rls in rows if not rls] == []

        api_roles = connection.scalars(
            text("SELECT rolname FROM pg_roles WHERE rolname IN ('anon', 'authenticated')")
        ).all()
        exposed = [
            (role, name)
            for role in api_roles
            for name, _ in rows
            if name not in TENANT_TABLES
            and connection.scalar(
                text(
                    "SELECT has_table_privilege(CAST(:role AS text), "
                    "format('public.%I', CAST(:name AS text)), 'SELECT,INSERT,UPDATE,DELETE')"
                ),
                {"role": role, "name": name},
            )
        ]
        assert exposed == []
