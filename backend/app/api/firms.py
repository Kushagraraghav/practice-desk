import re
import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.tenancy import ClientAssignment, Firm, FirmMembership, FirmRole, User
from app.schemas.tenancy import (
    AddMemberRequest,
    CreateFirmRequest,
    FirmResponse,
    MemberResponse,
    UpdateMemberRoleRequest,
)
from app.security.passwords import hash_password
from app.security.rbac import get_current_user, require_firm_admin, require_firm_member

router = APIRouter(prefix="/api/firms", tags=["firms"])


def _slugify(name: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "firm"
    return f"{base[:64]}-{uuid.uuid4().hex[:6]}"


@router.get("", response_model=list[FirmResponse])
def list_firms(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> list[FirmResponse]:
    rows = db.execute(
        select(Firm, FirmMembership.role)
        .join(FirmMembership, FirmMembership.firm_id == Firm.id)
        .where(FirmMembership.user_id == user.id)
        .order_by(Firm.created_at.asc())
    ).all()
    return [
        FirmResponse(id=firm.id, name=firm.name, slug=firm.slug, role=role, created_at=firm.created_at)
        for firm, role in rows
    ]


@router.post("", response_model=FirmResponse, status_code=status.HTTP_201_CREATED)
def create_firm(
    payload: CreateFirmRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> FirmResponse:
    firm = Firm(name=payload.name.strip(), slug=_slugify(payload.name))
    db.add(firm)
    db.flush()
    db.add(FirmMembership(firm_id=firm.id, user_id=user.id, role=FirmRole.OWNER))
    db.commit()
    db.refresh(firm)
    return FirmResponse(id=firm.id, name=firm.name, slug=firm.slug, role=FirmRole.OWNER, created_at=firm.created_at)


@router.get("/{firm_id}/members", response_model=list[MemberResponse])
def list_members(
    member_ctx: tuple[User, Firm, FirmMembership] = Depends(require_firm_member),
    db: Session = Depends(get_db),
) -> list[MemberResponse]:
    _, firm, membership = member_ctx
    if membership.role == FirmRole.CLIENT_USER:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Client users cannot list firm members")

    rows = db.execute(
        select(FirmMembership, User)
        .join(User, User.id == FirmMembership.user_id)
        .where(FirmMembership.firm_id == firm.id)
        .order_by(FirmMembership.created_at.asc())
    ).all()

    assignments = db.execute(
        select(ClientAssignment.user_id, ClientAssignment.client_workspace_id).where(
            ClientAssignment.firm_id == firm.id
        )
    ).all()
    assigned_map: dict[str, list[str]] = {}
    for uid, cid in assignments:
        assigned_map.setdefault(uid, []).append(cid)

    return [
        MemberResponse(
            membership_id=m.id,
            user_id=u.id,
            email=u.email,
            full_name=u.full_name,
            role=m.role,
            assigned_client_ids=assigned_map.get(u.id, []),
            created_at=m.created_at,
        )
        for m, u in rows
    ]


@router.post("/{firm_id}/members", response_model=MemberResponse, status_code=status.HTTP_201_CREATED)
def add_member(
    payload: AddMemberRequest,
    admin_ctx: tuple[User, Firm, FirmMembership] = Depends(require_firm_admin),
    db: Session = Depends(get_db),
) -> MemberResponse:
    _, firm, caller_membership = admin_ctx
    if payload.role == FirmRole.OWNER and caller_membership.role != FirmRole.OWNER:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only OWNER can assign OWNER role")

    normalized_email = payload.email.strip().lower()
    target_user = db.scalar(select(User).where(User.email == normalized_email))
    if not target_user:
        if not payload.password or not payload.full_name:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="User does not exist; provide full_name and password to provision account",
            )
        target_user = User(
            email=normalized_email,
            password_hash=hash_password(payload.password),
            full_name=payload.full_name.strip(),
        )
        db.add(target_user)
        db.flush()

    existing_membership = db.scalar(
        select(FirmMembership).where(
            FirmMembership.firm_id == firm.id,
            FirmMembership.user_id == target_user.id,
        )
    )
    if existing_membership:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="User is already a member of this firm")

    membership = FirmMembership(firm_id=firm.id, user_id=target_user.id, role=payload.role)
    db.add(membership)
    db.commit()
    db.refresh(membership)

    return MemberResponse(
        membership_id=membership.id,
        user_id=target_user.id,
        email=target_user.email,
        full_name=target_user.full_name,
        role=membership.role,
        assigned_client_ids=[],
        created_at=membership.created_at,
    )


@router.patch("/{firm_id}/members/{member_user_id}", response_model=MemberResponse)
def update_member_role(
    member_user_id: str,
    payload: UpdateMemberRoleRequest,
    admin_ctx: tuple[User, Firm, FirmMembership] = Depends(require_firm_admin),
    db: Session = Depends(get_db),
) -> MemberResponse:
    _, firm, caller_membership = admin_ctx
    if payload.role == FirmRole.OWNER and caller_membership.role != FirmRole.OWNER:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only OWNER can promote to OWNER")

    membership = db.scalar(
        select(FirmMembership).where(
            FirmMembership.firm_id == firm.id,
            FirmMembership.user_id == member_user_id,
        )
    )
    if not membership:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Member not found in this firm")

    membership.role = payload.role
    db.commit()
    db.refresh(membership)
    user = db.get(User, member_user_id)
    assigned_ids = db.scalars(
        select(ClientAssignment.client_workspace_id).where(
            ClientAssignment.firm_id == firm.id,
            ClientAssignment.user_id == member_user_id,
        )
    ).all()
    return MemberResponse(
        membership_id=membership.id,
        user_id=user.id,
        email=user.email,
        full_name=user.full_name,
        role=membership.role,
        assigned_client_ids=list(assigned_ids),
        created_at=membership.created_at,
    )
