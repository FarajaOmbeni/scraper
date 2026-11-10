from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest
from jumia_scraper.models import (
    AppTenant,
    ImmutableObservationError,
    ListingDraft,
    ListingImageAsset,
    ListingImageRole,
    ListingImageStatus,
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


def test_listing_image_retains_project_and_recommendation_identity(session: Session) -> None:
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
    )
    session.add(project)
    session.flush()
    asset_id = uuid.uuid4()
    session.add(
        ListingImageAsset(
            id=asset_id,
            tenant_id=tenant.id,
            listing_project_id=project.id,
            opportunity_score_id=score_id,
            created_by=user_id,
            asset_role=ListingImageRole.ORIGINAL,
            status=ListingImageStatus.UPLOADED,
            object_key=(f"seller-images/{tenant.id}/{project.id}/originals/{asset_id}.jpg"),
            original_filename="product-front.jpg",
            content_type="image/jpeg",
            size_bytes=425_000,
            content_sha256="a" * 64,
            etag='"example-etag"',
            uploaded_at=datetime.now(UTC),
        )
    )
    session.commit()

    stored = session.scalar(select(ListingImageAsset))
    assert stored is not None
    assert stored.tenant_id == project.tenant_id
    assert stored.listing_project_id == project.id
    assert stored.opportunity_score_id == project.opportunity_score_id
    assert stored.status is ListingImageStatus.UPLOADED


def test_listing_image_rejects_oversized_original(session: Session) -> None:
    session.add(
        ListingImageAsset(
            tenant_id=uuid.uuid4(),
            listing_project_id=uuid.uuid4(),
            opportunity_score_id=uuid.uuid4(),
            created_by=uuid.uuid4(),
            object_key="seller-images/tenant/project/originals/image.png",
            original_filename="image.png",
            content_type="image/png",
            size_bytes=10 * 1024 * 1024 + 1,
            content_sha256="b" * 64,
        )
    )

    with pytest.raises(IntegrityError):
        session.commit()


def test_processed_listing_image_retains_source_and_recipe(session: Session) -> None:
    user_id = uuid.uuid4()
    score_id = uuid.uuid4()
    tenant = AppTenant(name="Seller", slug="processed-seller")
    saved = SavedOpportunity(opportunity_score_id=score_id, created_by=user_id)
    tenant.saved_opportunities.append(saved)
    session.add(tenant)
    session.flush()
    project = ListingProject(
        tenant_id=tenant.id,
        saved_opportunity_id=saved.id,
        opportunity_score_id=score_id,
        created_by=user_id,
    )
    session.add(project)
    session.flush()
    original = ListingImageAsset(
        tenant_id=tenant.id,
        listing_project_id=project.id,
        opportunity_score_id=score_id,
        created_by=user_id,
        object_key=f"seller-images/{tenant.id}/{project.id}/originals/source.jpg",
        original_filename="source.jpg",
        content_type="image/jpeg",
        size_bytes=400_000,
        content_sha256="c" * 64,
        status=ListingImageStatus.UPLOADED,
    )
    session.add(original)
    session.flush()
    processed = ListingImageAsset(
        tenant_id=tenant.id,
        listing_project_id=project.id,
        opportunity_score_id=score_id,
        created_by=user_id,
        source_image_asset_id=original.id,
        asset_role=ListingImageRole.PROCESSED,
        status=ListingImageStatus.UPLOADED,
        object_key=f"seller-images/{tenant.id}/{project.id}/processed/output.jpg",
        original_filename="source-white-1500.jpg",
        content_type="image/jpeg",
        size_bytes=325_000,
        content_sha256="d" * 64,
        width_pixels=1500,
        height_pixels=1500,
        processing_profile="WHITE_CANVAS_V1",
        processing_metadata={"removedPixelBps": 4200},
    )
    session.add(processed)
    session.commit()

    stored = session.scalar(
        select(ListingImageAsset).where(ListingImageAsset.asset_role == ListingImageRole.PROCESSED)
    )
    assert stored is not None
    assert stored.source_image_asset_id == original.id
    assert stored.width_pixels == 1500
    assert stored.height_pixels == 1500
    assert stored.processing_profile == "WHITE_CANVAS_V1"


def test_processed_listing_image_requires_fixed_white_canvas_shape(session: Session) -> None:
    session.add(
        ListingImageAsset(
            tenant_id=uuid.uuid4(),
            listing_project_id=uuid.uuid4(),
            opportunity_score_id=uuid.uuid4(),
            created_by=uuid.uuid4(),
            source_image_asset_id=uuid.uuid4(),
            asset_role=ListingImageRole.PROCESSED,
            object_key="seller-images/tenant/project/processed/image.jpg",
            original_filename="image-white.jpg",
            content_type="image/jpeg",
            size_bytes=100_000,
            content_sha256="e" * 64,
            width_pixels=1200,
            height_pixels=1200,
            processing_profile="WHITE_CANVAS_V1",
            processing_metadata={"removedPixelBps": 3000},
        )
    )

    with pytest.raises(IntegrityError):
        session.commit()


def test_listing_draft_retains_project_and_recommendation_identity(session: Session) -> None:
    user_id = uuid.uuid4()
    score_id = uuid.uuid4()
    tenant = AppTenant(name="Draft Seller", slug="draft-seller")
    saved = SavedOpportunity(opportunity_score_id=score_id, created_by=user_id)
    tenant.saved_opportunities.append(saved)
    session.add(tenant)
    session.flush()
    project = ListingProject(
        tenant_id=tenant.id,
        saved_opportunity_id=saved.id,
        opportunity_score_id=score_id,
        created_by=user_id,
        status=ListingProjectStatus.DRAFTING,
    )
    session.add(project)
    session.flush()
    draft = ListingDraft(
        tenant_id=tenant.id,
        listing_project_id=project.id,
        opportunity_score_id=score_id,
        created_by=user_id,
        category_key="electronics",
        generated_content={"schemaVersion": "listing-draft-v1"},
    )
    session.add(draft)
    session.commit()

    stored = session.scalar(select(ListingDraft))
    assert stored is not None
    assert stored.tenant_id == project.tenant_id
    assert stored.listing_project_id == project.id
    assert stored.opportunity_score_id == project.opportunity_score_id
    assert stored.draft_number == 1
    assert stored.schema_version == "listing-draft-v1"
    assert stored.template_version == "deterministic-category-v1"

    stored.category_key = "home-office"
    with pytest.raises(ImmutableObservationError, match="generated listing drafts are immutable"):
        session.commit()
    session.rollback()


def test_listing_project_allows_only_one_initial_draft(session: Session) -> None:
    project_id = uuid.uuid4()
    for _ in range(2):
        session.add(
            ListingDraft(
                tenant_id=uuid.uuid4(),
                listing_project_id=project_id,
                opportunity_score_id=uuid.uuid4(),
                created_by=uuid.uuid4(),
                category_key="electronics",
                generated_content={"schemaVersion": "listing-draft-v1"},
            )
        )

    with pytest.raises(IntegrityError):
        session.commit()
