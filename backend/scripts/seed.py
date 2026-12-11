"""Database seeder for region_centroids, initial categories, and --demo 5-tier data.

Connects via MIGRATOR_DATABASE_URL (pe_migrator) because pe_app is SELECT-only on
region_centroids.
"""

from __future__ import annotations

import argparse
import json
import os
import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from productensure.core.config import BACKEND_DIR, Settings, get_settings
from productensure.core.database import build_engine
from productensure.core.security import hash_password, validate_password_strength
from productensure.models import (
    Batch,
    Category,
    Company,
    CompanyMember,
    CompanyRole,
    CompanyStatus,
    CompanyType,
    PartnerBrandLink,
    PartnerLinkStatus,
    PlatformRole,
    Product,
    RegionCentroid,
    User,
    UserStatus,
)

DEMO_PASSWORD = "TrueTraceDemo#2026"


def seed_region_centroids(session: Session) -> int:
    """Idempotently upsert seed region centroids from fixtures/region_centroids.json."""
    path = BACKEND_DIR / "fixtures" / "region_centroids.json"
    rows: list[dict[str, str]] = json.loads(path.read_text(encoding="utf-8"))
    for row in rows:
        stmt = pg_insert(RegionCentroid).values(
            region_code=row["region_code"],
            name=row["name"],
            lat=Decimal(row["lat"]),
            long=Decimal(row["long"]),
        )
        stmt = stmt.on_conflict_do_update(
            index_elements=[RegionCentroid.region_code],
            set_={
                "name": stmt.excluded.name,
                "lat": stmt.excluded.lat,
                "long": stmt.excluded.long,
            },
        )
        session.execute(stmt)
    return len(rows)


def seed_categories(session: Session) -> int:
    """Idempotently upsert initial product categories from fixtures/categories.json."""
    path = BACKEND_DIR / "fixtures" / "categories.json"
    rows: list[dict[str, str]] = json.loads(path.read_text(encoding="utf-8"))
    now = datetime.now(UTC)
    for row in rows:
        stmt = pg_insert(Category).values(
            name=row["name"],
            slug=row["slug"],
            description=row.get("description"),
            is_active=True,
            created_at=now,
            updated_at=now,
        )
        stmt = stmt.on_conflict_do_nothing(index_elements=[Category.slug])
        session.execute(stmt)
    return len(rows)


def _get_or_create_user(
    session: Session,
    *,
    email: str,
    phone: str | None = None,
    platform_role: PlatformRole = PlatformRole.NONE,
    password_hash: str,
) -> User:
    existing = session.execute(select(User).where(User.email == email)).scalar_one_or_none()
    if existing is not None:
        return existing
    user = User(
        id=uuid.uuid4(),
        email=email,
        phone=phone,
        password_hash=password_hash,
        platform_role=platform_role,
        status=UserStatus.ACTIVE,
    )
    session.add(user)
    session.flush()
    return user


def _get_or_create_company(
    session: Session,
    *,
    name: str,
    company_type: CompanyType,
    gstin: str | None,
    category_id: uuid.UUID | None,
    city: str,
    state: str,
    country: str = "India",
) -> Company:
    existing = session.execute(
        select(Company).where(Company.name == name, Company.type == company_type)
    ).scalar_one_or_none()
    if existing is not None:
        return existing
    company = Company(
        id=uuid.uuid4(),
        name=name,
        type=company_type,
        gstin=gstin,
        primary_category_id=category_id,
        city=city,
        state=state,
        country=country,
        status=CompanyStatus.ACTIVE,
    )
    session.add(company)
    session.flush()
    return company


def bootstrap_prod_super_admin(
    session: Session,
    *,
    email: str,
    password: str,
    settings: Settings | None = None,
) -> bool:
    """Idempotently create the initial production SUPER_ADMIN without demo companies.

    Returns True if a new SUPER_ADMIN user was created, False if already present.
    """
    cfg = settings or get_settings()
    normalized = email.strip().lower()
    if "@" not in normalized or "." not in normalized.split("@")[-1]:
        raise ValueError("Invalid SUPER_ADMIN email format.")
    if cfg.environment == "prod" and normalized.endswith(".local"):
        raise ValueError("Refusing to create a .local SUPER_ADMIN email when ENVIRONMENT=prod.")

    validate_password_strength(password, cfg)

    existing = session.execute(select(User).where(User.email == normalized)).scalar_one_or_none()
    if existing is not None:
        if existing.platform_role != PlatformRole.SUPER_ADMIN:
            raise RuntimeError(
                f"Existing user '{normalized}' has platform_role={existing.platform_role.value}; "
                "refusing automatic privilege escalation."
            )
        return False

    pw_hash = hash_password(password)
    session.add(
        User(
            id=uuid.uuid4(),
            email=normalized,
            phone=None,
            password_hash=pw_hash,
            platform_role=PlatformRole.SUPER_ADMIN,
            status=UserStatus.ACTIVE,
        )
    )
    session.flush()
    return True


def seed_demo_chain(session: Session) -> None:
    """Seed 1 Super Admin and a complete 5-tier authorized supply-chain demo."""
    pw_hash = hash_password(DEMO_PASSWORD)
    lubricants = session.execute(
        select(Category).where(Category.slug == "automotive-lubricants")
    ).scalar_one()

    _get_or_create_user(
        session,
        email="admin@productensure.local",
        platform_role=PlatformRole.SUPER_ADMIN,
        password_hash=pw_hash,
    )

    mfr = _get_or_create_company(
        session,
        name="Apex Lubricants Pvt Ltd",
        company_type=CompanyType.MANUFACTURER,
        gstin="27AABCA1234A1Z5",
        category_id=lubricants.id,
        city="Mumbai",
        state="Maharashtra",
    )
    mfr_user = _get_or_create_user(
        session,
        email="mfr@apexlubricants.local",
        phone="+919800000001",
        password_hash=pw_hash,
    )
    if (
        session.execute(
            select(CompanyMember).where(
                CompanyMember.user_id == mfr_user.id,
                CompanyMember.company_id == mfr.id,
            )
        ).scalar_one_or_none()
        is None
    ):
        session.add(
            CompanyMember(
                user_id=mfr_user.id,
                company_id=mfr.id,
                role=CompanyRole.COMPANY_ADMIN,
            )
        )

    product = session.execute(
        select(Product).where(Product.company_id == mfr.id, Product.sku == "APEX-5W30-4L")
    ).scalar_one_or_none()
    if product is None:
        product = Product(
            id=uuid.uuid4(),
            company_id=mfr.id,
            category_id=lubricants.id,
            sku="APEX-5W30-4L",
            name="Apex Synth 5W-30 Engine Oil",
            pack_size="4 Litres",
            mrp=Decimal("1850.00"),
            description="Fully synthetic BS-VI engine oil",
            consumer_helpline="1800-102-5555",
        )
        session.add(product)
        session.flush()

    batch = session.execute(
        select(Batch).where(Batch.product_id == product.id, Batch.batch_number == "BATCH-2026-001")
    ).scalar_one_or_none()
    if batch is None:
        session.add(
            Batch(
                id=uuid.uuid4(),
                company_id=mfr.id,
                product_id=product.id,
                batch_number="BATCH-2026-001",
                mfg_date=date(2026, 11, 1),
                exp_date=date(2028, 11, 1),
                total_units=200,
                generated_units=0,
            )
        )

    downstream_specs: list[tuple[str, CompanyType, str, str, str, str, str]] = [
        (
            "Metro Regional Distributors",
            CompanyType.DISTRIBUTOR,
            "27AABCM2222B1Z3",
            "Mumbai",
            "Maharashtra",
            "dist@metrodist.local",
            "+919800000002",
        ),
        (
            "City Bulk Suppliers",
            CompanyType.SUPPLIER,
            "27AABCC3333C1Z1",
            "Pune",
            "Maharashtra",
            "sup@citybulk.local",
            "+919800000003",
        ),
        (
            "Prime Auto Dealers",
            CompanyType.DEALER,
            "27AABCP4444D1Z9",
            "Nashik",
            "Maharashtra",
            "dealer@primeauto.local",
            "+919800000004",
        ),
        (
            "Star Auto Mart",
            CompanyType.RETAILER,
            "27AABCS5555E1Z7",
            "Thane",
            "Maharashtra",
            "retailer@starautomart.local",
            "+919800000005",
        ),
    ]

    now = datetime.now(UTC)
    prev_company = mfr
    prev_user = mfr_user
    for cname, ctype, gstin, city, state, uemail, uphone in downstream_specs:
        comp = _get_or_create_company(
            session,
            name=cname,
            company_type=ctype,
            gstin=gstin,
            category_id=lubricants.id,
            city=city,
            state=state,
        )
        usr = _get_or_create_user(
            session,
            email=uemail,
            phone=uphone,
            password_hash=pw_hash,
        )
        if (
            session.execute(
                select(CompanyMember).where(
                    CompanyMember.user_id == usr.id,
                    CompanyMember.company_id == comp.id,
                )
            ).scalar_one_or_none()
            is None
        ):
            session.add(
                CompanyMember(
                    user_id=usr.id,
                    company_id=comp.id,
                    role=CompanyRole.COMPANY_ADMIN,
                )
            )
        if (
            session.execute(
                select(PartnerBrandLink).where(
                    PartnerBrandLink.brand_company_id == mfr.id,
                    PartnerBrandLink.partner_company_id == comp.id,
                )
            ).scalar_one_or_none()
            is None
        ):
            session.add(
                PartnerBrandLink(
                    id=uuid.uuid4(),
                    brand_company_id=mfr.id,
                    partner_company_id=comp.id,
                    invited_by_company_id=prev_company.id,
                    invited_by_user_id=prev_user.id,
                    status=PartnerLinkStatus.ACTIVE,
                    approved_by=mfr_user.id,
                    approved_at=now,
                )
            )
        prev_company = comp
        prev_user = usr


def run_seed(
    *,
    include_demo: bool = False,
    super_admin_email: str | None = None,
    super_admin_password: str | None = None,
) -> tuple[int, int, bool]:
    """Execute base seed (regions + categories) and optional prod admin / non-prod demo seed."""
    settings = get_settings()
    if include_demo and settings.environment == "prod":
        raise RuntimeError("Refusing to run --demo seed when ENVIRONMENT=prod.")

    engine = build_engine(settings.sync_migrator_database_url)
    try:
        with Session(engine) as session:
            region_count = seed_region_centroids(session)
            category_count = seed_categories(session)
            if super_admin_email is not None or super_admin_password is not None:
                if not super_admin_email or not super_admin_password:
                    raise ValueError(
                        "Both SUPER_ADMIN email and password must be supplied for --prod-admin."
                    )
                bootstrap_prod_super_admin(
                    session,
                    email=super_admin_email,
                    password=super_admin_password,
                    settings=settings,
                )
            if include_demo:
                seed_demo_chain(session)
            session.commit()
            return (region_count, category_count, include_demo)
    finally:
        engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed ProductEnsure database.")
    parser.add_argument(
        "--demo",
        action="store_true",
        help="Also seed 1 Super Admin + 5-tier demo company chain (non-prod only).",
    )
    parser.add_argument(
        "--prod-admin",
        action="store_true",
        help=(
            "Idempotently bootstrap initial production SUPER_ADMIN using "
            "SUPER_ADMIN_EMAIL and SUPER_ADMIN_PASSWORD env vars (or --admin-email)."
        ),
    )
    parser.add_argument(
        "--admin-email",
        default=None,
        help="Optional email override for --prod-admin (defaults to SUPER_ADMIN_EMAIL env var).",
    )
    args = parser.parse_args()
    admin_email: str | None = None
    admin_password: str | None = None
    if args.prod_admin:
        admin_email = args.admin_email or os.getenv("SUPER_ADMIN_EMAIL", "")
        admin_password = os.getenv("SUPER_ADMIN_PASSWORD", "")
    regions, cats, demo = run_seed(
        include_demo=args.demo,
        super_admin_email=admin_email,
        super_admin_password=admin_password,
    )
    print(f"Seed complete: {regions} regions, {cats} categories, demo={demo}")


if __name__ == "__main__":
    _root = Path(__file__).resolve().parents[1]
    main()
