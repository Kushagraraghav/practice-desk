from datetime import datetime
from decimal import Decimal

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, Numeric, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, JSONType, generate_uuid, utcnow


class Extraction(Base):
    __tablename__ = "extractions"
    __table_args__ = (
        UniqueConstraint("document_id", name="uq_extraction_document"),
        Index("ix_extractions_tenant", "firm_id", "client_workspace_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_uuid)
    firm_id: Mapped[str] = mapped_column(String(36), ForeignKey("firms.id", ondelete="CASCADE"), index=True, nullable=False)
    client_workspace_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("client_workspaces.id", ondelete="CASCADE"), index=True, nullable=False
    )
    document_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("documents.id", ondelete="CASCADE"), index=True, nullable=False
    )

    document_type: Mapped[str] = mapped_column(String(64), default="general", nullable=False)
    summary_json: Mapped[dict | None] = mapped_column(JSONType, nullable=True)
    structured_tables_json: Mapped[list | None] = mapped_column(JSONType, nullable=True)
    extraction_version: Mapped[str] = mapped_column(String(32), default="v1", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class Invoice(Base):
    __tablename__ = "invoices"
    __table_args__ = (
        UniqueConstraint("document_id", "invoice_index", name="uq_invoice_doc_idx"),
        Index("ix_invoices_tenant", "firm_id", "client_workspace_id", "document_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_uuid)
    firm_id: Mapped[str] = mapped_column(String(36), ForeignKey("firms.id", ondelete="CASCADE"), index=True, nullable=False)
    client_workspace_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("client_workspaces.id", ondelete="CASCADE"), index=True, nullable=False
    )
    document_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("documents.id", ondelete="CASCADE"), index=True, nullable=False
    )
    invoice_index: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    vendor_name: Mapped[str | None] = mapped_column(String(512), nullable=True)
    vendor_gstin: Mapped[str | None] = mapped_column(String(32), nullable=True)
    supplier_name: Mapped[str | None] = mapped_column(String(512), nullable=True)
    manufacturer_name: Mapped[str | None] = mapped_column(String(512), nullable=True)
    manufacturer_gstin: Mapped[str | None] = mapped_column(String(32), nullable=True)
    bill_to_name: Mapped[str | None] = mapped_column(String(512), nullable=True)

    invoice_number: Mapped[str | None] = mapped_column(String(128), nullable=True)
    invoice_date: Mapped[str | None] = mapped_column(String(64), nullable=True)
    currency: Mapped[str | None] = mapped_column(String(16), nullable=True)

    # Null vs Zero: absent totals remain NULL
    displayed_total: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    calculated_row_total: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    has_mismatch: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    provenance_json: Mapped[dict | None] = mapped_column(JSONType, nullable=True)

    line_items: Mapped[list["InvoiceLineItem"]] = relationship(back_populates="invoice", cascade="all, delete-orphan")


class InvoiceLineItem(Base):
    __tablename__ = "invoice_line_items"
    __table_args__ = (
        UniqueConstraint("invoice_id", "line_index", name="uq_line_item_invoice_idx"),
        Index("ix_line_items_tenant", "firm_id", "client_workspace_id", "document_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_uuid)
    firm_id: Mapped[str] = mapped_column(String(36), ForeignKey("firms.id", ondelete="CASCADE"), index=True, nullable=False)
    client_workspace_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("client_workspaces.id", ondelete="CASCADE"), index=True, nullable=False
    )
    invoice_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("invoices.id", ondelete="CASCADE"), index=True, nullable=False
    )
    document_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("documents.id", ondelete="CASCADE"), index=True, nullable=False
    )
    line_index: Mapped[int] = mapped_column(Integer, nullable=False)

    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Null vs Zero: absent values are strictly NULL
    quantity: Mapped[Decimal | None] = mapped_column(Numeric(14, 4), nullable=True)
    unit_price: Mapped[Decimal | None] = mapped_column(Numeric(14, 4), nullable=True)
    tax_amount: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    amount: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    page_number: Mapped[int] = mapped_column(Integer, nullable=False)
    provenance_json: Mapped[dict | None] = mapped_column(JSONType, nullable=True)

    invoice: Mapped["Invoice"] = relationship(back_populates="line_items")


class ExtractionWarning(Base):
    __tablename__ = "extraction_warnings"
    __table_args__ = (
        Index("ix_warnings_tenant", "firm_id", "client_workspace_id", "document_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_uuid)
    firm_id: Mapped[str] = mapped_column(String(36), ForeignKey("firms.id", ondelete="CASCADE"), index=True, nullable=False)
    client_workspace_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("client_workspaces.id", ondelete="CASCADE"), index=True, nullable=False
    )
    document_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("documents.id", ondelete="CASCADE"), index=True, nullable=False
    )

    page_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    warning_type: Mapped[str] = mapped_column(String(64), nullable=False)  # needs_review | invoice_total_mismatch | ocr_low_confidence
    status: Mapped[str] = mapped_column(String(32), default="needs_review", nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    details_json: Mapped[dict | None] = mapped_column(JSONType, nullable=True)
    provenance_json: Mapped[dict | None] = mapped_column(JSONType, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
