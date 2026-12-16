from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.tenancy import ClientAssignment, ClientWorkspace, Firm, FirmMembership, FirmRole, User
from app.schemas.tenancy import AssignClientRequest, ClientWorkspaceResponse, CreateClientRequest
from app.security.rbac import require_firm_admin, require_firm_member

router = APIRouter(prefix="/api/firms/{firm_id}/clients", tags=["clients"])


@router.get("", response_model=list[ClientWorkspaceResponse])
def list_clients(
    member_ctx: tuple[User, Firm, FirmMembership] = Depends(require_firm_member),
    db: Session = Depends(get_db),
) -> list[ClientWorkspaceResponse]:
    user, firm, membership = member_ctx
    if membership.role in (FirmRole.OWNER, FirmRole.ADMIN):
        clients = db.scalars(
            select(ClientWorkspace)
            .where(ClientWorkspace.firm_id == firm.id)
            .order_by(ClientWorkspace.created_at.asc())
        ).all()
    else:
        clients = db.scalars(
            select(ClientWorkspace)
            .join(ClientAssignment, ClientAssignment.client_workspace_id == ClientWorkspace.id)
            .where(
                ClientWorkspace.firm_id == firm.id,
                ClientAssignment.firm_id == firm.id,
                ClientAssignment.user_id == user.id,
            )
            .order_by(ClientWorkspace.created_at.asc())
        ).all()
    return [ClientWorkspaceResponse.model_validate(c) for c in clients]


@router.post("", response_model=ClientWorkspaceResponse, status_code=status.HTTP_201_CREATED)
def create_client(
    payload: CreateClientRequest,
    admin_ctx: tuple[User, Firm, FirmMembership] = Depends(require_firm_admin),
    db: Session = Depends(get_db),
) -> ClientWorkspaceResponse:
    _, firm, _ = admin_ctx
    client = ClientWorkspace(
        firm_id=firm.id,
        name=payload.name.strip(),
        code=payload.code.strip() if payload.code else None,
    )
    db.add(client)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A client workspace with this name already exists in the firm",
        )
    db.refresh(client)
    return ClientWorkspaceResponse.model_validate(client)


@router.post("/{client_workspace_id}/assignments", status_code=status.HTTP_201_CREATED)
def assign_user_to_client(
    client_workspace_id: str,
    payload: AssignClientRequest,
    admin_ctx: tuple[User, Firm, FirmMembership] = Depends(require_firm_admin),
    db: Session = Depends(get_db),
) -> dict:
    _, firm, _ = admin_ctx
    client = db.scalar(
        select(ClientWorkspace).where(
            ClientWorkspace.id == client_workspace_id,
            ClientWorkspace.firm_id == firm.id,
        )
    )
    if not client:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Client workspace not found")

    target_membership = db.scalar(
        select(FirmMembership).where(
            FirmMembership.firm_id == firm.id,
            FirmMembership.user_id == payload.user_id,
        )
    )
    if not target_membership:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User is not a member of this firm")

    existing = db.scalar(
        select(ClientAssignment).where(
            ClientAssignment.client_workspace_id == client.id,
            ClientAssignment.user_id == payload.user_id,
        )
    )
    if existing:
        return {"assigned": True, "client_workspace_id": client.id, "user_id": payload.user_id}

    assignment = ClientAssignment(
        firm_id=firm.id,
        client_workspace_id=client.id,
        user_id=payload.user_id,
    )
    db.add(assignment)
    db.commit()
    return {"assigned": True, "client_workspace_id": client.id, "user_id": payload.user_id}


@router.delete("/{client_workspace_id}/assignments/{user_id}")
def unassign_user_from_client(
    client_workspace_id: str,
    user_id: str,
    admin_ctx: tuple[User, Firm, FirmMembership] = Depends(require_firm_admin),
    db: Session = Depends(get_db),
) -> dict:
    _, firm, _ = admin_ctx
    assignment = db.scalar(
        select(ClientAssignment).where(
            ClientAssignment.firm_id == firm.id,
            ClientAssignment.client_workspace_id == client_workspace_id,
            ClientAssignment.user_id == user_id,
        )
    )
    if not assignment:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Assignment not found")
    db.delete(assignment)
    db.commit()
    return {"assigned": False, "client_workspace_id": client_workspace_id, "user_id": user_id}
