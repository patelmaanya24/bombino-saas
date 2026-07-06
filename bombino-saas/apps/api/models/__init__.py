from sqlalchemy import Column, String, Numeric, Boolean, Enum as SQLEnum, ForeignKey, Integer, SmallInteger, JSON, DateTime
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import declarative_base, relationship
from sqlalchemy.sql import func
import uuid

Base = declarative_base()

class User(Base):
    __tablename__ = 'users'
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name = Column(String(120), nullable=False)
    email = Column(String(255), unique=True, nullable=False)
    password_hash = Column(String, nullable=False)
    role = Column(SQLEnum('owner', 'manager', 'staff', name='user_roles'), default='staff', nullable=False)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

class Roll(Base):
    __tablename__ = 'rolls'
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    code = Column(String(50), unique=True, nullable=False)
    company = Column(SQLEnum('Bombino', 'TKB Impex', name='company_enum'), nullable=False)
    total_y = Column(Numeric(10, 3), nullable=False)
    total_x = Column(Numeric(10, 3), nullable=False)
    status = Column(SQLEnum('ONGOING', 'SEAL_PACKED', name='roll_status'), default='ONGOING', nullable=False)
    is_deleted = Column(Boolean, default=False)
    created_by = Column(UUID(as_uuid=True), ForeignKey('users.id'))
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
    cuts = relationship("Cut", back_populates="roll")

class Cut(Base):
    __tablename__ = 'cuts'
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    roll_id = Column(UUID(as_uuid=True), ForeignKey('rolls.id'), nullable=False)
    order_id = Column(UUID(as_uuid=True), ForeignKey('orders.id'), nullable=True)
    cut_y = Column(Numeric(10, 3), nullable=False)
    cut_x = Column(Numeric(10, 3), nullable=False)
    units = Column(SmallInteger, default=1, nullable=False)
    corner = Column(SQLEnum('TL', 'TR', 'BL', 'BR', name='corner_enum'), default='TL', nullable=False)
    pos_x = Column(Numeric(10, 3), nullable=False)
    pos_y = Column(Numeric(10, 3), nullable=False)
    placed_at = Column(DateTime(timezone=True), server_default=func.now())
    placed_by = Column(UUID(as_uuid=True), ForeignKey('users.id'))
    roll = relationship("Roll", back_populates="cuts")

class Order(Base):
    __tablename__ = 'orders'
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    order_number = Column(String(30), unique=True, nullable=False)
    order_type = Column(SQLEnum('Roll', 'Felt', name='order_type_enum'), nullable=False)
    status = Column(SQLEnum('PENDING', 'FULFILLED', 'CANCELLED', name='order_status'), default='PENDING', nullable=False)
    client_id = Column(UUID(as_uuid=True), ForeignKey('clients.id'), nullable=True)
    customer_name = Column(String(150), nullable=False)
    customer_address = Column(String)
    customer_state = Column(String(80))
    customer_gstin = Column(String(20))
    roll_id = Column(UUID(as_uuid=True), ForeignKey('rolls.id'), nullable=True)
    felt_id = Column(UUID(as_uuid=True), ForeignKey('felts.id'), nullable=True)
    cut_y = Column(Numeric(10, 3))
    cut_x = Column(Numeric(10, 3))
    units = Column(Integer)
    corner = Column(SQLEnum('TL', 'TR', 'BL', 'BR', name='corner_enum'))
    rate = Column(Numeric(10, 2), nullable=False)
    total_price = Column(Numeric(12, 2), nullable=False)
    company = Column(SQLEnum('Bombino', 'TKB Impex', name='company_enum'), nullable=False)
    created_by = Column(UUID(as_uuid=True), ForeignKey('users.id'))
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    fulfilled_at = Column(DateTime(timezone=True), nullable=True)

class Client(Base):
    __tablename__ = 'clients'
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name = Column(String(150), nullable=False)
    client_type = Column(SQLEnum('roll', 'felt', name='client_type_enum'), nullable=False)
    address = Column(String)
    state = Column(String(80))
    gstin = Column(String(20))
    rate_per_sqm = Column(Numeric(10, 2))
    total_rate = Column(Numeric(10, 2))
    felt_code = Column(String(50), ForeignKey('felts.code'))
    is_deleted = Column(Boolean, default=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

class Felt(Base):
    __tablename__ = 'felts'
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    code = Column(String(50), unique=True, nullable=False)
    company = Column(SQLEnum('Bombino', 'TKB Impex', name='company_enum'), nullable=False)
    available_units = Column(Integer, default=0, nullable=False)
    is_deleted = Column(Boolean, default=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
