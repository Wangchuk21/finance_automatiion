"""SQLAlchemy models for all tables."""

import enum
import json
from datetime import date, datetime
from decimal import Decimal
from typing import Optional, List

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.session import Base


class ContractState(str, enum.Enum):
    """Contract state enumeration."""

    ACTIVE = "active"
    MISSING_REVIEW = "missing_review"
    CLOSED = "closed"
    REOPENED = "reopened"


class InstallmentStatus(str, enum.Enum):
    """Installment status enumeration."""

    PENDING = "pending"
    PARTIAL = "partial"
    PAID = "paid"
    OVERDUE = "overdue"
    WAIVED = "waived"


class UploadStatus(str, enum.Enum):
    """Upload status enumeration."""

    PENDING = "pending"
    CONFIRMED = "confirmed"
    ROLLED_BACK = "rolled_back"


class Contract(Base):
    """Main contracts table."""

    __tablename__ = "contracts"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    reference: Mapped[str] = mapped_column(String(100), unique=True, nullable=False, index=True)
    item: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    brand: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    region: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    cost_center: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    ministry_agency: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    payment_type: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    emi_months: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    customer: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    cid: Mapped[Optional[str]] = mapped_column(String(50), nullable=True, index=True)
    mobile: Mapped[Optional[str]] = mapped_column(String(50), nullable=True, index=True)
    email: Mapped[Optional[str]] = mapped_column(String(255), nullable=True, index=True)

    # Dates
    contract_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    start_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    end_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)

    # Financial
    monthly_deduction: Mapped[Optional[Decimal]] = mapped_column(Numeric(15, 2), nullable=True)
    sales_amount: Mapped[Optional[Decimal]] = mapped_column(Numeric(15, 2), nullable=True)
    gst: Mapped[Optional[Decimal]] = mapped_column(Numeric(15, 2), nullable=True)

    # State
    state: Mapped[ContractState] = mapped_column(
        Enum(ContractState, native_enum=False),
        default=ContractState.ACTIVE,
        nullable=False,
        index=True,
    )

    # Timestamps
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    # Relationships
    installments: Mapped[list["Installment"]] = relationship(
        "Installment", back_populates="contract", lazy="dynamic"
    )
    closures: Mapped[list["ContractClosure"]] = relationship(
        "ContractClosure", back_populates="contract", lazy="dynamic"
    )

    __table_args__ = (
        Index("ix_contracts_customer_cid", "customer", "cid"),
        Index("ix_contracts_brand_region", "brand", "region"),
        CheckConstraint("monthly_deduction >= 0", name="ck_monthly_deduction_nonneg"),
        CheckConstraint("sales_amount >= 0", name="ck_sales_amount_nonneg"),
        CheckConstraint("gst >= 0", name="ck_gst_nonneg"),
    )

    @property
    def channel(self) -> str:
        """Derived channel ('internal' or 'external')."""
        from app.importer.column_map import derive_channel
        ch, _ = derive_channel(self.payment_type)
        return ch

    def __repr__(self) -> str:
        return f"<Contract(id={self.id}, reference='{self.reference}', state='{self.state}')>"


class Installment(Base):
    """Installments for each contract."""

    __tablename__ = "installments"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    contract_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("contracts.id", ondelete="CASCADE"), nullable=False, index=True
    )
    due_month: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    due_amount: Mapped[Decimal] = mapped_column(Numeric(15, 2), nullable=True)
    received_amount: Mapped[Decimal] = mapped_column(Numeric(15, 2), default=Decimal("0"), nullable=False)
    salary_amount: Mapped[Optional[Decimal]] = mapped_column(Numeric(15, 2), nullable=True)
    external_amount: Mapped[Optional[Decimal]] = mapped_column(Numeric(15, 2), nullable=True)
    cell_status: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    status: Mapped[InstallmentStatus] = mapped_column(
        Enum(InstallmentStatus, native_enum=False),
        default=InstallmentStatus.PENDING,
        nullable=False,
        index=True,
    )

    # Timestamps
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    # Relationships
    contract: Mapped["Contract"] = relationship("Contract", back_populates="installments")
    history: Mapped[list["InstallmentHistory"]] = relationship(
        "InstallmentHistory", back_populates="installment", lazy="dynamic"
    )

    __table_args__ = (
        UniqueConstraint("contract_id", "due_month", name="uq_installment_contract_month"),
        CheckConstraint("due_amount >= 0", name="ck_due_amount_nonneg"),
        CheckConstraint("received_amount >= 0", name="ck_received_amount_nonneg"),
        Index("ix_installments_contract_due", "contract_id", "due_month"),
    )

    def __repr__(self) -> str:
        return f"<Installment(id={self.id}, contract_id={self.contract_id}, due_month={self.due_month}, status={self.status})>"


class InstallmentHistory(Base):
    """History of installment status changes per upload."""

    __tablename__ = "installment_history"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    installment_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("installments.id", ondelete="CASCADE"), nullable=False, index=True
    )
    upload_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("uploads.id", ondelete="CASCADE"), nullable=False, index=True
    )
    previous_status: Mapped[Optional[InstallmentStatus]] = mapped_column(
        Enum(InstallmentStatus, native_enum=False), nullable=True
    )
    new_status: Mapped[InstallmentStatus] = mapped_column(
        Enum(InstallmentStatus, native_enum=False), nullable=False
    )
    previous_received: Mapped[Optional[Decimal]] = mapped_column(Numeric(15, 2), nullable=True)
    new_received: Mapped[Decimal] = mapped_column(Numeric(15, 2), nullable=False)
    changed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    # Relationships
    installment: Mapped["Installment"] = relationship("Installment", back_populates="history")
    upload: Mapped["Upload"] = relationship("Upload", back_populates="installment_history")

    __table_args__ = (
        Index("ix_installment_history_installment_upload", "installment_id", "upload_id"),
    )

    def __repr__(self) -> str:
        return f"<InstallmentHistory(installment_id={self.installment_id}, upload_id={self.upload_id}, status={self.new_status})>"


class Upload(Base):
    """File upload tracking."""

    __tablename__ = "uploads"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    checksum: Mapped[str] = mapped_column(String(64), nullable=False, index=True)  # SHA256
    uploaded_by: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.id"), nullable=False)
    upload_time: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    as_of_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    status: Mapped[UploadStatus] = mapped_column(
        Enum(UploadStatus, native_enum=False),
        default=UploadStatus.PENDING,
        nullable=False,
        index=True,
    )
    summary: Mapped[Optional[str]] = mapped_column(Text, nullable=True)  # JSON summary
    
    # M2: Additional fields for snapshot/comparison
    previous_upload_id: Mapped[Optional[int]] = mapped_column(
        BigInteger, ForeignKey("uploads.id"), nullable=True
    )
    comparison_summary: Mapped[Optional[str]] = mapped_column(Text, nullable=True)  # JSON comparison results
    missing_contracts_count: Mapped[int] = mapped_column(default=0, nullable=False)
    missing_share: Mapped[Optional[Decimal]] = mapped_column(Numeric(5, 4), nullable=True)  # Share of missing contracts
    wrong_file_warning: Mapped[bool] = mapped_column(default=False, nullable=False)
    missing_share_threshold: Mapped[Decimal] = mapped_column(Numeric(5, 4), default=Decimal("0.10"), nullable=False)

    # Timestamps
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    # Relationships
    uploader: Mapped["User"] = relationship("User", back_populates="uploads")
    installment_history: Mapped[list["InstallmentHistory"]] = relationship(
        "InstallmentHistory", back_populates="upload", lazy="dynamic"
    )
    closures: Mapped[list["ContractClosure"]] = relationship(
        "ContractClosure", back_populates="upload", lazy="dynamic"
    )
    previous_upload: Mapped[Optional["Upload"]] = relationship(
        "Upload", remote_side=[id], foreign_keys=[previous_upload_id]
    )

    __table_args__ = (
        UniqueConstraint("checksum", name="uq_upload_checksum"),
        Index("ix_uploads_uploader_time", "uploaded_by", "upload_time"),
    )

    def __repr__(self) -> str:
        return f"<Upload(id={self.id}, file_name='{self.file_name}', status={self.status})>"


class ContractClosure(Base):
    """Contract closure records."""

    __tablename__ = "contract_closures"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    contract_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("contracts.id", ondelete="CASCADE"), nullable=False, index=True
    )
    upload_id: Mapped[Optional[int]] = mapped_column(
        BigInteger, ForeignKey("uploads.id", ondelete="SET NULL"), nullable=True
    )
    reason: Mapped[str] = mapped_column(String(200), nullable=False)
    note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    balance_at_closing: Mapped[Decimal] = mapped_column(Numeric(15, 2), nullable=False)
    closed_by: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.id"), nullable=False)
    closed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    # Relationships
    contract: Mapped["Contract"] = relationship("Contract", back_populates="closures")
    upload: Mapped[Optional["Upload"]] = relationship("Upload", back_populates="closures")
    closer: Mapped["User"] = relationship("User", foreign_keys=[closed_by])

    __table_args__ = (
        Index("ix_contract_closures_contract_closed", "contract_id", "closed_at"),
    )

    def __repr__(self) -> str:
        return f"<ContractClosure(contract_id={self.contract_id}, reason='{self.reason}')>"


class Contact(Base):
    """Contact information for customers."""

    __tablename__ = "contacts"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    cid: Mapped[str] = mapped_column(String(50), unique=True, nullable=False, index=True)
    email: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    mobile: Mapped[Optional[str]] = mapped_column(String(20), nullable=True, index=True)
    source: Mapped[str] = mapped_column(String(50), nullable=False, default="manual")
    last_synced_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    history: Mapped[Optional[str]] = mapped_column(Text, nullable=True)  # JSON history

    # Timestamps
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    __table_args__ = (
        Index("ix_contacts_email", "email"),
    )

    def __repr__(self) -> str:
        return f"<Contact(cid='{self.cid}', email='{self.email}')>"


class NotificationTemplate(Base):
    """Notification templates."""

    __tablename__ = "notification_templates"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    channel: Mapped[str] = mapped_column(String(20), nullable=False)  # email, sms, push
    subject: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    body_template: Mapped[str] = mapped_column(Text, nullable=False)
    variables: Mapped[Optional[str]] = mapped_column(Text, nullable=True)  # JSON schema
    is_active: Mapped[bool] = mapped_column(default=True, nullable=False)

    # Timestamps
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    def __repr__(self) -> str:
        return f"<NotificationTemplate(name='{self.name}', channel='{self.channel}')>"


class Notification(Base):
    """Notifications sent to users/customers."""

    __tablename__ = "notifications"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    template_id: Mapped[Optional[int]] = mapped_column(
        BigInteger, ForeignKey("notification_templates.id", ondelete="SET NULL"), nullable=True
    )
    recipient_type: Mapped[str] = mapped_column(String(20), nullable=False)  # user, customer
    recipient_id: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    channel: Mapped[str] = mapped_column(String(20), nullable=False)
    subject: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="pending", nullable=False, index=True)
    sent_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    meta: Mapped[Optional[str]] = mapped_column(Text, nullable=True)  # JSON metadata

    # Timestamps
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    # Relationships
    template: Mapped[Optional["NotificationTemplate"]] = relationship("NotificationTemplate")

    __table_args__ = (
        Index("ix_notifications_recipient_status", "recipient_type", "recipient_id", "status"),
        Index("ix_notifications_created", "created_at"),
    )

    def __repr__(self) -> str:
        return f"<Notification(id={self.id}, recipient={self.recipient_id}, status={self.status})>"


import enum

class UserRole(str, enum.Enum):
    """User role enumeration."""

    ADMIN = "admin"
    FINANCE_UPLOADER = "finance_uploader"
    VIEWER = "viewer"
    FINANCE_DUE = "finance_due"
    SALES_STOCK = "sales_stock"


class User(Base):
    """System users."""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    username: Mapped[str] = mapped_column(String(100), unique=True, nullable=False, index=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    full_name: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    is_active: Mapped[bool] = mapped_column(default=True, nullable=False)
    role: Mapped[str] = mapped_column(
        String(20), default=UserRole.VIEWER.value, nullable=False
    )

    # Password change enforcement
    must_change_password: Mapped[bool] = mapped_column(default=True, nullable=False)
    password_changed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    password_history: Mapped[Optional[str]] = mapped_column(Text, nullable=True)  # JSON array of last 3 hashes

    # Token version for invalidation
    token_version: Mapped[int] = mapped_column(default=1, nullable=False)

    # Account lockout
    failed_login_count: Mapped[int] = mapped_column(default=0, nullable=False)
    locked_until: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    # Temporary password expiry
    temp_password_expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    # TOTP fields (for upload confirmation)
    totp_secret: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    totp_enabled: Mapped[bool] = mapped_column(default=False, nullable=False)
    totp_recovery_codes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)  # JSON array
    totp_failed_attempts: Mapped[int] = mapped_column(default=0, nullable=False)
    totp_locked_until: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    # Timestamps
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
    last_login: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    # Relationships
    uploads: Mapped[list["Upload"]] = relationship("Upload", back_populates="uploader")
    closures: Mapped[list["ContractClosure"]] = relationship("ContractClosure", back_populates="closer")

    __table_args__ = (
        Index("ix_users_email_active", "email", "is_active"),
        CheckConstraint(
            "role IN ('admin', 'finance_uploader', 'viewer', 'finance_due', 'sales_stock')",
            name="ck_users_role",
        ),
    )

    def __repr__(self) -> str:
        return f"<User(id={self.id}, username='{self.username}', role='{self.role}')>"

    @property
    def password_history_list(self) -> List[str]:
        """Get password history as list of hashes."""
        if not self.password_history:
            return []
        try:
            return json.loads(self.password_history)
        except Exception:
            return []

    def add_password_to_history(self, password_hash: str) -> None:
        """Add a password hash to history, keeping only last 3."""
        history = self.password_history_list
        # Include current password in history (so total = current + last 3 = 4)
        if self.password_hash and self.password_hash not in history:
            history.insert(0, self.password_hash)
        history.insert(0, password_hash)
        self.password_history = json.dumps(history[:4])  # Keep current + last 3


class AuditLog(Base):
    """Audit log for all important actions."""

    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    user_id: Mapped[Optional[int]] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    action: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    entity_type: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    entity_id: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    old_values: Mapped[Optional[str]] = mapped_column(Text, nullable=True)  # JSON
    new_values: Mapped[Optional[str]] = mapped_column(Text, nullable=True)  # JSON
    ip_address: Mapped[Optional[str]] = mapped_column(String(45), nullable=True)
    user_agent: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # Timestamps
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False, index=True
    )

    __table_args__ = (
        Index("ix_audit_log_entity", "entity_type", "entity_id"),
        Index("ix_audit_log_user_action", "user_id", "action"),
    )

    def __repr__(self) -> str:
        return f"<AuditLog(action='{self.action}', entity={self.entity_type}:{self.entity_id})>"


class SalesTransaction(Base):
    """Line item from a BTL sales report upload."""

    __tablename__ = "sales_transactions"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    upload_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("uploads.id", ondelete="CASCADE"), nullable=False, index=True
    )
    row_number: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)

    item_code: Mapped[Optional[str]] = mapped_column(String(50), nullable=True, index=True)
    item_name: Mapped[Optional[str]] = mapped_column(String(300), nullable=True)
    item_group: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    item_sub_group: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    uom: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)

    collection_from: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    reference: Mapped[Optional[str]] = mapped_column(String(100), nullable=True, index=True)
    cost_center: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    warehouse: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    sales_order_type: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    customer_group: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    payment_type: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    credit_sale: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
    emi_months: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    customer_type: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    customer: Mapped[Optional[str]] = mapped_column(String(300), nullable=True)
    customer_name: Mapped[Optional[str]] = mapped_column(String(300), nullable=True)
    cid: Mapped[Optional[str]] = mapped_column(String(50), nullable=True, index=True)
    bank_account_no: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    mobile: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    serial_no: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    sim_type: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    business_activity: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    posting_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True, index=True)

    region_override: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    updated_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_by: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)

    rate: Mapped[Optional[Decimal]] = mapped_column(Numeric(15, 2), nullable=True)
    qty: Mapped[Optional[Decimal]] = mapped_column(Numeric(18, 3), nullable=True)
    comm_amount: Mapped[Optional[Decimal]] = mapped_column(Numeric(15, 2), nullable=True)
    taxable_amount: Mapped[Optional[Decimal]] = mapped_column(Numeric(15, 2), nullable=True)
    tds_amount: Mapped[Optional[Decimal]] = mapped_column(Numeric(15, 2), nullable=True)
    tds_de_by_customer: Mapped[Optional[Decimal]] = mapped_column(Numeric(15, 2), nullable=True)
    amount: Mapped[Optional[Decimal]] = mapped_column(Numeric(15, 2), nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        UniqueConstraint("upload_id", "row_number", name="uq_sales_transaction_upload_row"),
        Index("ix_sales_transactions_date_ref", "posting_date", "reference"),
        Index("ix_sales_transactions_item", "item_code", "posting_date"),
    )

    def __repr__(self) -> str:
        return f"<SalesTransaction(id={self.id}, reference='{self.reference}', item='{self.item_code}')>"


class StockBalance(Base):
    """Material balance snapshot from a stock balance report upload."""

    __tablename__ = "stock_balances"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    upload_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("uploads.id", ondelete="CASCADE"), nullable=False, index=True
    )
    row_number: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)

    material_code: Mapped[Optional[str]] = mapped_column(String(50), nullable=True, index=True)
    material_name: Mapped[Optional[str]] = mapped_column(String(300), nullable=True)
    material_group: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    material_sub_group: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    warehouse: Mapped[Optional[str]] = mapped_column(String(200), nullable=True, index=True)
    stock_uom: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)

    opening_qty: Mapped[Optional[Decimal]] = mapped_column(Numeric(18, 3), nullable=True)
    opening_value: Mapped[Optional[Decimal]] = mapped_column(Numeric(18, 2), nullable=True)
    receipt_qty: Mapped[Optional[Decimal]] = mapped_column(Numeric(18, 3), nullable=True)
    receipt_value: Mapped[Optional[Decimal]] = mapped_column(Numeric(18, 2), nullable=True)
    issue_qty: Mapped[Optional[Decimal]] = mapped_column(Numeric(18, 3), nullable=True)
    issue_value: Mapped[Optional[Decimal]] = mapped_column(Numeric(18, 2), nullable=True)
    balance_qty: Mapped[Optional[Decimal]] = mapped_column(Numeric(18, 3), nullable=True)
    balance_value: Mapped[Optional[Decimal]] = mapped_column(Numeric(18, 2), nullable=True)
    map_price: Mapped[Optional[Decimal]] = mapped_column(Numeric(15, 2), nullable=True)
    company: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    from_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    to_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True, index=True)

    region_override: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    updated_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_by: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        UniqueConstraint("upload_id", "row_number", name="uq_stock_balance_upload_row"),
        Index("ix_stock_balances_material_warehouse", "material_code", "warehouse"),
        Index("ix_stock_balances_period", "from_date", "to_date"),
    )

    def __repr__(self) -> str:
        return f"<StockBalance(id={self.id}, material='{self.material_code}', warehouse='{self.warehouse}')>"