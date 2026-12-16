import re
import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.config import get_settings
from app.models.tenancy import ClientAssignment, ClientWorkspace, Firm, FirmMembership, FirmRole, User
from app.schemas.auth import AuthResponse, FirmSummary, LoginRequest, RegisterRequest, UserResponse
from app.security.passwords import create_access_token, hash_password, verify_password
from app.security.rbac import get_current_user

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _slugify(name: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "firm"
    return f"{base[:64]}-{uuid.uuid4().hex[:6]}"


def _list_user_firms(db: Session, user_id: str) -> list[FirmSummary]:
    rows = db.execute(
        select(Firm, FirmMembership.role)
        .join(FirmMembership, FirmMembership.firm_id == Firm.id)
        .where(FirmMembership.user_id == user_id)
        .order_by(Firm.created_at.asc())
    ).all()
    return [
        FirmSummary(id=firm.id, name=firm.name, slug=firm.slug, role=role, created_at=firm.created_at)
        for firm, role in rows
    ]


@router.post("/register", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
def register(payload: RegisterRequest, db: Session = Depends(get_db)) -> AuthResponse:
    normalized_email = payload.email.strip().lower()
    existing = db.scalar(select(User).where(User.email == normalized_email))
    if existing:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email is already registered")

    user = User(
        email=normalized_email,
        password_hash=hash_password(payload.password),
        full_name=payload.full_name.strip(),
    )
    db.add(user)
    db.flush()

    if payload.firm_name:
        firm = Firm(name=payload.firm_name.strip(), slug=_slugify(payload.firm_name))
        db.add(firm)
        db.flush()
        db.add(FirmMembership(firm_id=firm.id, user_id=user.id, role=FirmRole.OWNER))

    db.commit()
    db.refresh(user)
    token = create_access_token(user.id, user.email)
    return AuthResponse(
        access_token=token,
        user=UserResponse.model_validate(user),
        firms=_list_user_firms(db, user.id),
    )


@router.post("/login", response_model=AuthResponse)
def login(payload: LoginRequest, db: Session = Depends(get_db)) -> AuthResponse:
    normalized_email = payload.email.strip().lower()
    user = db.scalar(select(User).where(User.email == normalized_email))
    if not user or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid email or password")
    if not user.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Account is disabled")

    token = create_access_token(user.id, user.email)
    return AuthResponse(
        access_token=token,
        user=UserResponse.model_validate(user),
        firms=_list_user_firms(db, user.id),
    )


@router.get("/me")
def me(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict:
    return {
        "user": UserResponse.model_validate(user),
        "firms": _list_user_firms(db, user.id),
    }


@router.post("/demo/initialize")
def initialize_demo(db: Session = Depends(get_db)) -> dict:
    settings = get_settings()
    if not settings.DEMO_MODE:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Demo environment is disabled")

    password_hash = hash_password(settings.DEMO_PASSWORD)

    def ensure_user(email: str, full_name: str) -> User:
        user = db.scalar(select(User).where(User.email == email))
        if user:
            if not user.is_active:
                user.is_active = True
            user.password_hash = password_hash
            user.full_name = full_name
            return user
        user = User(email=email, password_hash=password_hash, full_name=full_name)
        db.add(user)
        db.flush()
        return user

    def ensure_firm(name: str) -> Firm:
        firm = db.scalar(select(Firm).where(Firm.name == name))
        if firm:
            return firm
        firm = Firm(name=name, slug=_slugify(name))
        db.add(firm)
        db.flush()
        return firm

    def ensure_membership(firm: Firm, user: User, role: FirmRole) -> FirmMembership:
        membership = db.scalar(
            select(FirmMembership).where(
                FirmMembership.firm_id == firm.id,
                FirmMembership.user_id == user.id,
            )
        )
        if membership:
            membership.role = role
            return membership
        membership = FirmMembership(firm_id=firm.id, user_id=user.id, role=role)
        db.add(membership)
        db.flush()
        return membership

    def ensure_client(firm: Firm, name: str, code: str) -> ClientWorkspace:
        client = db.scalar(
            select(ClientWorkspace).where(
                ClientWorkspace.firm_id == firm.id,
                ClientWorkspace.name == name,
            )
        )
        if client:
            return client
        client = ClientWorkspace(firm_id=firm.id, name=name, code=code)
        db.add(client)
        db.flush()
        return client

    def ensure_assignment(firm: Firm, client: ClientWorkspace, user: User) -> None:
        assignment = db.scalar(
            select(ClientAssignment).where(
                ClientAssignment.firm_id == firm.id,
                ClientAssignment.client_workspace_id == client.id,
                ClientAssignment.user_id == user.id,
            )
        )
        if not assignment:
            db.add(ClientAssignment(
                firm_id=firm.id,
                client_workspace_id=client.id,
                user_id=user.id,
            ))

    owner_a = ensure_user("owner.a@practicedesk.example", "Apex Practice Owner")
    alice = ensure_user("alice.a@practicedesk.example", "Alice Accountant")
    bob = ensure_user("bob.a@practicedesk.example", "Bob Accountant")
    client_juniper = ensure_user("client.juniper@practicedesk.example", "Juniper Client")
    owner_b = ensure_user("owner.b@practicedesk.example", "Summit Practice Owner")

    firm_a = ensure_firm("Apex Ledger LLP")
    firm_b = ensure_firm("Summit Tax Associates")

    ensure_membership(firm_a, owner_a, FirmRole.OWNER)
    ensure_membership(firm_a, alice, FirmRole.ACCOUNTANT)
    ensure_membership(firm_a, bob, FirmRole.ACCOUNTANT)
    ensure_membership(firm_a, client_juniper, FirmRole.CLIENT_USER)
    ensure_membership(firm_b, owner_b, FirmRole.OWNER)

    juniper = ensure_client(firm_a, "Juniper Transit", "JT-01")
    meridian = ensure_client(firm_a, "Meridian Venue Works", "MVW-02")
    cedar = ensure_client(firm_a, "Cedar Fulfilment", "CF-03")
    harbor = ensure_client(firm_b, "Harbor Retail Group", "HRG-01")

    ensure_assignment(firm_a, juniper, alice)
    ensure_assignment(firm_a, cedar, alice)
    ensure_assignment(firm_a, meridian, bob)
    ensure_assignment(firm_a, juniper, client_juniper)

    db.commit()
    return {
        "initialized": True,
        "password": settings.DEMO_PASSWORD,
        "accounts": [
            {"label": "Firm Owner", "email": owner_a.email, "firm": firm_a.name},
            {"label": "Juniper + Cedar Accountant", "email": alice.email, "firm": firm_a.name},
            {"label": "Meridian Accountant", "email": bob.email, "firm": firm_a.name},
            {"label": "Juniper Client User", "email": client_juniper.email, "firm": firm_a.name},
            {"label": "Separate Firm Owner", "email": owner_b.email, "firm": firm_b.name},
        ],
    }
