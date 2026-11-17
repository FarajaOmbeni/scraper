"""Close crawler tables to the public Data API.

Revision ID: 20261117_0025
Revises: 20261117_0024
Create Date: 2026-11-17

Supabase exposes every table in the public schema through its Data API and, by default, grants
new tables to the `anon` and `authenticated` roles. The browser's publishable key is public, so
ten crawler tables were readable and writable by anyone (crawl_runs, crawler_controls,
monitoring_targets, raw_artifacts, parser_failures, crawl_health_reports, data_quality_reports,
category_rank_window_features, listing_observations_default and alembic_version).

This migration:
- enables row-level security on every table in the public schema. Crawler tables get no
  policies, so `anon` and `authenticated` see nothing. The crawler and the SECURITY DEFINER
  research RPCs run as `postgres`, which bypasses RLS, so they are unaffected;
- revokes all privileges on every non-tenant table from `anon` and `authenticated`; and
- stops future tables from being granted to those roles by default. Tenant tables already grant
  `authenticated` explicitly in their own migrations.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "20261117_0025"
down_revision: str | None = "20261117_0024"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Seller-owned tables keep their existing RLS policies and explicit `authenticated` grants.
TENANT_TABLES = (
    "app_tenants",
    "tenant_members",
    "tenant_category_preferences",
    "saved_opportunities",
    "listing_projects",
    "listing_image_assets",
    "listing_drafts",
)


def upgrade() -> None:
    tenant_list = ", ".join(f"'{name}'" for name in TENANT_TABLES)
    op.execute(
        f"""
        DO $migration$
        DECLARE
            table_record record;
            api_roles text[] := ARRAY(
                SELECT rolname FROM pg_roles WHERE rolname IN ('anon', 'authenticated')
            );
            api_role text;
        BEGIN
            FOR table_record IN
                SELECT c.relname
                FROM pg_class AS c
                JOIN pg_namespace AS n ON n.oid = c.relnamespace
                WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p')
            LOOP
                EXECUTE format(
                    'ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY', table_record.relname
                );
                IF table_record.relname NOT IN ({tenant_list}) THEN
                    FOREACH api_role IN ARRAY api_roles LOOP
                        EXECUTE format(
                            'REVOKE ALL ON TABLE public.%I FROM %I',
                            table_record.relname,
                            api_role
                        );
                    END LOOP;
                END IF;
            END LOOP;

            FOREACH api_role IN ARRAY api_roles LOOP
                EXECUTE format(
                    'ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON TABLES FROM %I',
                    api_role
                );
                EXECUTE format(
                    'ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON SEQUENCES FROM %I',
                    api_role
                );
            END LOOP;
        END
        $migration$;

        NOTIFY pgrst, 'reload schema';
        """
    )


def downgrade() -> None:
    # Re-opening crawler tables to the public Data API would restore a security exposure, so the
    # downgrade intentionally leaves RLS enabled and privileges revoked.
    pass
