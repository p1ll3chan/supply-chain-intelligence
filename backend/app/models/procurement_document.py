from sqlalchemy import Column, Integer, String, DateTime, ForeignKey, JSON, Text, Enum as SQLEnum
from sqlalchemy.sql import func
import enum
from app.database.session import Base
from app.models.tenancy import TenantOwned


class DocumentType(str, enum.Enum):
    RFQ_LETTER = "RFQ_LETTER"
    NDA = "NDA"
    SUPPLY_AGREEMENT = "SUPPLY_AGREEMENT"
    PURCHASE_ORDER = "PURCHASE_ORDER"


class DocumentStatus(str, enum.Enum):
    DRAFT = "DRAFT"
    SENT = "SENT"
    ACCEPTED = "ACCEPTED"
    SIGNED = "SIGNED"
    REJECTED = "REJECTED"


class ProcurementDocument(TenantOwned, Base):
    """Paperwork generated for a supplier relationship (RFQ letter, NDA, agreement, PO)."""
    __tablename__ = "procurement_documents"

    id = Column(Integer, primary_key=True, index=True)
    doc_type = Column(SQLEnum(DocumentType), nullable=False)
    status = Column(SQLEnum(DocumentStatus), nullable=False, default=DocumentStatus.DRAFT)
    title = Column(String, nullable=False)
    content = Column(Text, nullable=False)
    version = Column(Integer, nullable=False, default=1)

    supplier_id = Column(Integer, ForeignKey("suppliers.id"), nullable=False, index=True)
    component_id = Column(Integer, ForeignKey("components.id"), nullable=True)
    rfq_id = Column(Integer, ForeignKey("rfqs.id"), nullable=True)
    purchase_order_id = Column(Integer, ForeignKey("purchase_orders.id"), nullable=True)
    buyer_profile_id = Column(Integer, ForeignKey("buyer_profiles.id"), nullable=True)

    terms = Column(JSON, nullable=True)   # structured terms used to render the document
    created_by = Column(String, nullable=False, default="agent")
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())


class MessageChannel(str, enum.Enum):
    EMAIL = "EMAIL"
    WHATSAPP = "WHATSAPP"
    PORTAL = "PORTAL"


class MessageDirection(str, enum.Enum):
    OUTBOUND = "OUTBOUND"
    INBOUND = "INBOUND"


class MessageStatus(str, enum.Enum):
    DRAFT = "DRAFT"        # waiting for human approval
    APPROVED = "APPROVED"
    SENT = "SENT"
    RECEIVED = "RECEIVED"
    FAILED = "FAILED"


class CommunicationMessage(TenantOwned, Base):
    """One message in the buyer <-> supplier thread. Outbound messages start as DRAFT."""
    __tablename__ = "communication_messages"

    id = Column(Integer, primary_key=True, index=True)
    supplier_id = Column(Integer, ForeignKey("suppliers.id"), nullable=False, index=True)
    direction = Column(SQLEnum(MessageDirection), nullable=False)
    channel = Column(SQLEnum(MessageChannel), nullable=False, default=MessageChannel.EMAIL)
    status = Column(SQLEnum(MessageStatus), nullable=False, default=MessageStatus.DRAFT)
    subject = Column(String, nullable=True)
    body = Column(Text, nullable=False)

    rfq_id = Column(Integer, ForeignKey("rfqs.id"), nullable=True)
    purchase_order_id = Column(Integer, ForeignKey("purchase_orders.id"), nullable=True)
    document_id = Column(Integer, ForeignKey("procurement_documents.id"), nullable=True)
    agent_run_id = Column(Integer, ForeignKey("agent_runs.id"), nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now())
    sent_at = Column(DateTime(timezone=True), nullable=True)


class AgentRun(TenantOwned, Base):
    """Audit trail of one agent task: the goal, every tool call, and the outcome."""
    __tablename__ = "agent_runs"

    id = Column(Integer, primary_key=True, index=True)
    goal = Column(Text, nullable=False)
    mode = Column(String, nullable=False)          # llm | playbook
    status = Column(String, nullable=False, default="running")  # running, completed, failed
    context = Column(JSON, nullable=True)
    steps = Column(JSON, nullable=False, default=list)
    summary = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    finished_at = Column(DateTime(timezone=True), nullable=True)
