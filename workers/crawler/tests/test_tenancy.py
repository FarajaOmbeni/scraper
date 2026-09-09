from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest
from jumia_scraper.models import (
    AppTenant,
    ListingProject,
    ListingProjectStatus,
    SavedOpportunity,
    SourcingStatus,
    TenantCategoryPreference,
    TenantMember,
    TenantMemberRole,
)
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session


def test_tenant_records_keep_members_and_preferences_scoped(session: Session) -> None:
    owner_id = uuid.uuid4()
    tenant = AppTenant(name="Nairobi Seller Lab", slug="nairobi-seller-lab")
    tenant.members.append(TenantMember(user_id=owner_id, role=TenantMemberRole.OWNER))
    tenant.category_preferences.append(
        TenantCategoryPreference(
            category_key="phones-tablets",
            category_name="Phones & Tablets",
            created_by=owner_id,
        )
    )
    session.add(tenant)
    session.commit()

    stored = session.scalar(select(AppTenant).where(AppTenant.slug == "nairobi-seller-lab"))

    assert stored is not None
    assert stored.members[0].user_id == owner_id
    assert stored.members[0].role is TenantMemberRole.OWNER
    assert stored.category_preferences[0].category_key == "phones-tablets"


def test_category_can_be_selected_once_per_tenant(session: Session) -> None:
    user_id = uuid.uuid4()
    tenant = AppTenant(name="Seller", slug="seller")
    tenant.category_preferences.extend(
        [
            TenantCategoryPreference(
                category_key="electronics",
                category_name="Electronics",
                created_by=user_id,
            ),
            TenantCategoryPreference(
                category_key="electronics",
                category_name="Electronics",
                created_by=user_id,
            ),
        ]
    )
    session.add(tenant)

    with pytest.raises(IntegrityError):
        session.commit()


def test_saved_opportunity_retains_exact_score_and_workflow_state(session: Session) -> None:
    user_id = uuid.uuid4()
    score_id = uuid.uuid4()
    original_time = datetime(2026, 9, 1, 8, 0, tzinfo=UTC)
    tenant = AppTenant(name="Seller", slug="seller")
    saved = SavedOpportunity(
        opportunity_score_id=score_id,
        created_by=user_id,
        status=SourcingStatus.EVALUATING,
        landed_cost_minor=125_000,
        notes="Check supplier lead time",
        created_at=original_time,
        updated_at=original_time,
    )
    tenant.saved_opportunities.append(saved)
    session.add(tenant)
    session.commit()

    saved.status = SourcingStatus.SOURCING
    session.commit()

    stored = session.scalar(select(SavedOpportunity))
    assert stored is not None
    assert stored.tenant_id == tenant.id
    assert stored.opportunity_score_id == score_id
    assert stored.created_by == user_id
    assert stored.status is SourcingStatus.SOURCING
    assert stored.updated_at > original_time


def test_saved_opportunity_rejects_negative_landed_cost(session: Session) -> None:
    tenant = AppTenant(name="Seller", slug="seller")
    tenant.saved_opportunities.append(
        SavedOpportunity(
            opportunity_score_id=uuid.uuid4(),
            created_by=uuid.uuid4(),
            status=SourcingStatus.SAVED,
            landed_cost_minor=-1,
        )
    )
    session.add(tenant)

    with pytest.raises(IntegrityError):
        session.commit()


def test_listing_project_carries_exact_saved_recommendation_identity(session: Session) -> None:
    user_id = uuid.uuid4()
    score_id = uuid.uuid4()
    tenant = AppTenant(name="Seller", slug="seller")
    saved = SavedOpportunity(
        opportunity_score_id=score_id,
        created_by=user_id,
        status=SourcingStatus.SOURCING,
    )
    tenant.saved_opportunities.append(saved)
    session.add(tenant)
    session.flush()

    project = ListingProject(
        tenant_id=tenant.id,
        saved_opportunity_id=saved.id,
        opportunity_score_id=score_id,
        created_by=user_id,
        status=ListingProjectStatus.STARTED,
    )
    session.add(project)
    session.commit()

    stored = session.scalar(select(ListingProject))
    assert stored is not None
    assert stored.tenant_id == tenant.id
    assert stored.saved_opportunity_id == saved.id
    assert stored.opportunity_score_id == score_id
    assert stored.status is ListingProjectStatus.STARTED


def test_one_listing_project_is_allowed_per_saved_opportunity(session: Session) -> None:
    user_id = uuid.uuid4()
    score_id = uuid.uuid4()
    tenant = AppTenant(name="Seller", slug="seller")
    saved = SavedOpportunity(
        opportunity_score_id=score_id,
        created_by=user_id,
        status=SourcingStatus.SAVED,
    )
    tenant.saved_opportunities.append(saved)
    session.add(tenant)
    session.flush()
    for _ in range(2):
        session.add(
            ListingProject(
                tenant_id=tenant.id,
                saved_opportunity_id=saved.id,
                opportunity_score_id=score_id,
                created_by=user_id,
            )
        )

    with pytest.raises(IntegrityError):
        session.commit()
