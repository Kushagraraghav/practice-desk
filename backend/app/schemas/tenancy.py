from datetime import datetime
from pydantic import BaseModel, EmailStr, Field

from app.models.tenancy import FirmRole


class CreateFirmRequest(BaseModel):
    name: str = Field(min_length=2, max_length=255)


class FirmResponse(BaseModel):
    id: str
    name: str
    slug: str
    role: FirmRole | None = None
    created_at: datetime

    model_config = {"from_attributes": True}


class AddMemberRequest(BaseModel):
    email: EmailStr
    role: FirmRole = FirmRole.ACCOUNTANT
    full_name: str | None = Field(default=None, min_length=1, max_length=255)
    password: str | None = Field(default=None, min_length=8, max_length=128)


class UpdateMemberRoleRequest(BaseModel):
    role: FirmRole


class MemberResponse(BaseModel):
    membership_id: str
    user_id: str
    email: str
    full_name: str
    role: FirmRole
    assigned_client_ids: list[str] = []
    created_at: datetime


class CreateClientRequest(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    code: str | None = Field(default=None, max_length=64)


class ClientWorkspaceResponse(BaseModel):
    id: str
    firm_id: str
    name: str
    code: str | None
    index_version: int
    created_at: datetime

    model_config = {"from_attributes": True}


class AssignClientRequest(BaseModel):
    user_id: str
