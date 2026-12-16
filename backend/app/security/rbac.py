from dataclasses import dataclass

from fastapi import Depends, HTTPException, Path, Query, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.documents import Document
from app.models.tenancy import ClientAssignment, ClientWorkspace, Firm, FirmMembership, FirmRole, User
from app.security.passwords import decode_access_token

bearer_scheme = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class WorkspaceContext:
    user: User
    firm: Firm
    membership: FirmMembership
    client_workspace: ClientWorkspace


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    token: str | None = Query(default=None, include_in_schema=False),
    db: Session = Depends(get_db),
) -> User:
    raw_token = credentials.credentials if credentials else token
    if not raw_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
            headers={"WWW-Authenticate": "Bearer"},
        )
    payload = decode_access_token(raw_token)
    user = db.get(User, payload["sub"])
    if not user or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found or inactive")
    return user


def require_firm_member(
    firm_id: str = Path(...),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> tuple[User, Firm, FirmMembership]:
    firm = db.get(Firm, firm_id)
    if not firm:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Firm not found")
    membership = db.scalar(
        select(FirmMembership).where(
            FirmMembership.firm_id == firm_id,
            FirmMembership.user_id == user.id,
        )
    )
    if not membership:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not a member of this firm")
    return user, firm, membership


def require_firm_admin(
    member_ctx: tuple[User, Firm, FirmMembership] = Depends(require_firm_member),
) -> tuple[User, Firm, FirmMembership]:
    user, firm, membership = member_ctx
    if membership.role not in (FirmRole.OWNER, FirmRole.ADMIN):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Firm OWNER or ADMIN role required")
    return user, firm, membership


def require_workspace_access(
    firm_id: str = Path(...),
    client_workspace_id: str = Path(...),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> WorkspaceContext:
    firm = db.get(Firm, firm_id)
    if not firm:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Firm not found")

    membership = db.scalar(
        select(FirmMembership).where(
            FirmMembership.firm_id == firm_id,
            FirmMembership.user_id == user.id,
        )
    )
    if not membership:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized for this firm")

    client = db.scalar(
        select(ClientWorkspace).where(
            ClientWorkspace.id == client_workspace_id,
            ClientWorkspace.firm_id == firm_id,
        )
    )
    if not client:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Client workspace not found in this firm")

    if membership.role not in (FirmRole.OWNER, FirmRole.ADMIN):
        assignment = db.scalar(
            select(ClientAssignment).where(
                ClientAssignment.firm_id == firm_id,
                ClientAssignment.client_workspace_id == client_workspace_id,
                ClientAssignment.user_id == user.id,
            )
        )
        if not assignment:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Not assigned to this client workspace",
            )

    return WorkspaceContext(
        user=user,
        firm=firm,
        membership=membership,
        client_workspace=client,
    )


def require_non_client_writer(
    ctx: WorkspaceContext = Depends(require_workspace_access),
) -> WorkspaceContext:
    """Restricts administrative/retry/delete actions away from CLIENT_USER if desired, while allowing uploads."""
    if ctx.membership.role == FirmRole.CLIENT_USER:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Action requires firm staff role (OWNER, ADMIN, or ACCOUNTANT)",
        )
    return ctx


def get_authorized_document(
    db: Session,
    ctx: WorkspaceContext,
    document_id: str,
) -> Document:
    doc = db.scalar(
        select(Document).where(
            Document.id == document_id,
            Document.firm_id == ctx.firm.id,
            Document.client_workspace_id == ctx.client_workspace.id,
        )
    )
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found in active workspace")
    return doc
