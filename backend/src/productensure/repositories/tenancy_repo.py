"""Tenant-scoped repositories requiring explicit TenantContext (database.md §4)."""

import uuid
from datetime import UTC, datetime

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session, aliased

from productensure.core.pagination import DecodedCursor
from productensure.core.tenancy import TenantContext
from productensure.models.auth import User
from productensure.models.enums import (
    COMPANY_TIER_RANK,
    CompanyRole,
    CompanyStatus,
    CompanyType,
    PartnerLinkStatus,
)
from productensure.models.tenancy import (
    Category,
    Company,
    CompanyMember,
    PartnerBrandLink,
    PartnerInvite,
)


class MemberRepository:
    """Tenant repository for `company_members` (`company_id = ctx.company_id`)."""

    @staticmethod
    def list_members(
        db: Session,
        ctx: TenantContext,
        *,
        limit: int,
        cursor: DecodedCursor | None,
    ) -> list[tuple[CompanyMember, User]]:
        stmt = (
            select(CompanyMember, User)
            .join(User, User.id == CompanyMember.user_id)
            .where(CompanyMember.company_id == ctx.company_id)
        )
        if cursor is not None:
            stmt = stmt.where(
                or_(
                    CompanyMember.created_at < cursor.sort_value,
                    and_(
                        CompanyMember.created_at == cursor.sort_value,
                        CompanyMember.user_id < cursor.row_id,
                    ),
                )
            )
        stmt = stmt.order_by(CompanyMember.created_at.desc(), CompanyMember.user_id.desc()).limit(
            limit + 1
        )
        return [(m, u) for m, u in db.execute(stmt).all()]

    @staticmethod
    def get_member(
        db: Session,
        ctx: TenantContext,
        *,
        user_id: uuid.UUID,
    ) -> CompanyMember | None:
        return db.execute(
            select(CompanyMember).where(
                CompanyMember.company_id == ctx.company_id,
                CompanyMember.user_id == user_id,
            )
        ).scalar_one_or_none()

    @staticmethod
    def count_admins(db: Session, ctx: TenantContext) -> int:
        rows = db.execute(
            select(CompanyMember.user_id).where(
                CompanyMember.company_id == ctx.company_id,
                CompanyMember.role == CompanyRole.COMPANY_ADMIN,
            )
        ).all()
        return len(rows)

    @staticmethod
    def get_company(db: Session, ctx: TenantContext) -> Company | None:
        return db.execute(
            select(Company).where(Company.id == ctx.company_id)
        ).scalar_one_or_none()


class PartnerRepository:
    """Tenant repository enforcing brand & intermediary visibility predicates (database.md §4)."""

    @staticmethod
    def list_active_categories(
        db: Session,
        _ctx: TenantContext,
        *,
        q: str | None,
        limit: int,
        cursor: DecodedCursor | None,
    ) -> list[Category]:
        stmt = select(Category).where(Category.is_active.is_(True))
        if q:
            stmt = stmt.where(Category.name.ilike(f"%{q.strip()}%"))
        if cursor is not None:
            stmt = stmt.where(
                or_(
                    Category.created_at < cursor.sort_value,
                    and_(
                        Category.created_at == cursor.sort_value,
                        Category.id < cursor.row_id,
                    ),
                )
            )
        stmt = stmt.order_by(Category.created_at.desc(), Category.id.desc()).limit(limit + 1)
        return list(db.execute(stmt).scalars().all())

    @staticmethod
    def list_partner_links(
        db: Session,
        ctx: TenantContext,
        *,
        brand_id: uuid.UUID | None,
        partner_type: CompanyType | None,
        status: PartnerLinkStatus | None,
        q: str | None,
        limit: int,
        cursor: DecodedCursor | None,
    ) -> list[tuple[PartnerBrandLink, Company]]:
        partner_co = aliased(Company)
        stmt = select(PartnerBrandLink, partner_co).join(
            partner_co, partner_co.id == PartnerBrandLink.partner_company_id
        )

        if ctx.company_type == CompanyType.MANUFACTURER:
            stmt = stmt.where(PartnerBrandLink.brand_company_id == ctx.company_id)
            if status is not None:
                stmt = stmt.where(PartnerBrandLink.status == status)
        else:
            # Intermediaries see ACTIVE downstream partners sharing an ACTIVE brand link
            # plus their own invited PENDING_APPROVAL submissions.
            active_rank = COMPANY_TIER_RANK[ctx.company_type]
            downstream_types = [
                ctype for ctype, rank in COMPANY_TIER_RANK.items() if rank > active_rank
            ]
            my_active_brands = select(PartnerBrandLink.brand_company_id).where(
                PartnerBrandLink.partner_company_id == ctx.company_id,
                PartnerBrandLink.status == PartnerLinkStatus.ACTIVE,
            )
            stmt = stmt.where(
                PartnerBrandLink.brand_company_id.in_(my_active_brands),
                partner_co.type.in_(downstream_types),
                or_(
                    and_(
                        PartnerBrandLink.status == PartnerLinkStatus.ACTIVE,
                        partner_co.status == CompanyStatus.ACTIVE,
                    ),
                    and_(
                        PartnerBrandLink.status == PartnerLinkStatus.PENDING_APPROVAL,
                        PartnerBrandLink.invited_by_company_id == ctx.company_id,
                    ),
                ),
            )
            if brand_id is not None:
                stmt = stmt.where(PartnerBrandLink.brand_company_id == brand_id)
            if status is not None:
                stmt = stmt.where(PartnerBrandLink.status == status)

        if partner_type is not None:
            stmt = stmt.where(partner_co.type == partner_type)
        if q:
            pattern = f"%{q.strip()}%"
            stmt = stmt.where(
                or_(partner_co.name.ilike(pattern), partner_co.city.ilike(pattern))
            )
        if cursor is not None:
            stmt = stmt.where(
                or_(
                    PartnerBrandLink.created_at < cursor.sort_value,
                    and_(
                        PartnerBrandLink.created_at == cursor.sort_value,
                        PartnerBrandLink.id < cursor.row_id,
                    ),
                )
            )
        stmt = stmt.order_by(
            PartnerBrandLink.created_at.desc(), PartnerBrandLink.id.desc()
        ).limit(limit + 1)
        return [(link, co) for link, co in db.execute(stmt).all()]

    @staticmethod
    def list_authorized_brands(
        db: Session,
        ctx: TenantContext,
    ) -> list[tuple[uuid.UUID, str]]:
        """List active manufacturer brands linked to `ctx.company_id`."""
        if ctx.company_type == CompanyType.MANUFACTURER:
            row = db.execute(
                select(Company.id, Company.name).where(Company.id == ctx.company_id)
            ).first()
            return [(row[0], row[1])] if row is not None else []
        stmt = (
            select(Company.id, Company.name)
            .join(PartnerBrandLink, PartnerBrandLink.brand_company_id == Company.id)
            .where(
                PartnerBrandLink.partner_company_id == ctx.company_id,
                PartnerBrandLink.status == PartnerLinkStatus.ACTIVE,
                Company.status == CompanyStatus.ACTIVE,
            )
            .order_by(Company.name.asc(), Company.id.asc())
        )
        return [(row[0], row[1]) for row in db.execute(stmt).all()]

    @staticmethod
    def get_brand_link_for_brand(
        db: Session,
        ctx: TenantContext,
        *,
        partner_company_id: uuid.UUID,
    ) -> tuple[PartnerBrandLink, Company] | None:
        row = db.execute(
            select(PartnerBrandLink, Company)
            .join(Company, Company.id == PartnerBrandLink.partner_company_id)
            .where(
                PartnerBrandLink.brand_company_id == ctx.company_id,
                PartnerBrandLink.partner_company_id == partner_company_id,
            )
            .with_for_update()
        ).first()
        return (row[0], row[1]) if row is not None else None

    @staticmethod
    def get_inviter_brand_link(
        db: Session,
        ctx: TenantContext,
        *,
        brand_company_id: uuid.UUID,
    ) -> PartnerBrandLink | None:
        return db.execute(
            select(PartnerBrandLink).where(
                PartnerBrandLink.brand_company_id == brand_company_id,
                PartnerBrandLink.partner_company_id == ctx.company_id,
            )
        ).scalar_one_or_none()

    @staticmethod
    def get_existing_brand_partner_link(
        db: Session,
        _ctx: TenantContext,
        *,
        brand_company_id: uuid.UUID,
        partner_company_id: uuid.UUID,
    ) -> PartnerBrandLink | None:
        return db.execute(
            select(PartnerBrandLink).where(
                PartnerBrandLink.brand_company_id == brand_company_id,
                PartnerBrandLink.partner_company_id == partner_company_id,
            )
        ).scalar_one_or_none()

    @staticmethod
    def save_partner_invite(
        db: Session,
        ctx: TenantContext,
        *,
        token_hash: str,
        brand_company_id: uuid.UUID,
        target_type: CompanyType,
        invited_email: str | None,
        invited_phone: str | None,
        max_uses: int,
        expires_at: datetime,
    ) -> PartnerInvite:
        invite = PartnerInvite(
            id=uuid.uuid4(),
            token_hash=token_hash,
            brand_company_id=brand_company_id,
            inviter_company_id=ctx.company_id,
            target_type=target_type,
            invited_email=invited_email,
            invited_phone=invited_phone,
            max_uses=max_uses,
            used_count=0,
            expires_at=expires_at,
            created_by=ctx.user_id,
            created_at=datetime.now(UTC),
        )
        db.add(invite)
        db.flush()
        return invite

    @staticmethod
    def find_company_by_gstin(
        db: Session,
        _ctx: TenantContext,
        *,
        gstin: str,
    ) -> Company | None:
        return db.execute(select(Company).where(Company.gstin == gstin)).scalar_one_or_none()

    @staticmethod
    def find_company_by_contact_and_type(
        db: Session,
        _ctx: TenantContext,
        *,
        phone: str | None,
        email: str | None,
        target_type: CompanyType,
    ) -> tuple[Company | None, User | None]:
        user: User | None = None
        if phone:
            user = db.execute(select(User).where(User.phone == phone)).scalar_one_or_none()
        if user is None and email:
            user = db.execute(select(User).where(User.email == email)).scalar_one_or_none()
        if user is None:
            return None, None
        company = db.execute(
            select(Company)
            .join(CompanyMember, CompanyMember.company_id == Company.id)
            .where(CompanyMember.user_id == user.id, Company.type == target_type)
            .order_by(Company.created_at.asc(), Company.id.asc())
            .limit(1)
        ).scalar_one_or_none()
        return company, user
