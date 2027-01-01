from sqlalchemy import Column, String, Float, Boolean, Integer, JSON, DateTime, Text, ForeignKey
from sqlalchemy.orm import declarative_base
from sqlalchemy.sql import func
import uuid

Base = declarative_base()


def _new_id() -> str:
    return str(uuid.uuid4())


class User(Base):
    __tablename__ = "users"

    id = Column(String(64), primary_key=True, default=_new_id)
    name = Column(String(120), nullable=False)
    email = Column(String(255), unique=True, nullable=False)
    password_hash = Column(String, nullable=False)
    role = Column(String(30), default="staff", nullable=False)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class Roll(Base):
    __tablename__ = "rolls"

    id = Column(String(64), primary_key=True, default=_new_id)
    code = Column(String(80), nullable=False)
    company = Column(String(50), nullable=False)
    y = Column(Float, nullable=False)
    x = Column(Float, nullable=False)
    status = Column(String(30), default="ONGOING", nullable=False)
    cuts = Column(JSON, default=list, nullable=False)
    product_id = Column(String(30), nullable=True)
    lot_code = Column(String(80), nullable=True)
    lot_date = Column(String(40), nullable=True, default="")
    is_deleted = Column(Boolean, default=False, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class Felt(Base):
    __tablename__ = "felts"

    id = Column(String(64), primary_key=True, default=_new_id)
    code = Column(String(80), nullable=False)
    felt_code = Column(String(40), nullable=True, default="")
    company = Column(String(50), nullable=False)
    units = Column(Integer, default=0, nullable=False)
    product_id = Column(String(30), nullable=True)
    lot_code = Column(String(80), nullable=True)
    lot_date = Column(String(40), nullable=True, default="")
    reorder_meta = Column(JSON, nullable=True, default=dict)
    is_deleted = Column(Boolean, default=False, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class Client(Base):
    __tablename__ = "clients"

    id = Column(String(64), primary_key=True, default=_new_id)
    client_type = Column(String(20), nullable=False, default="general")  # unified general client
    name = Column(String(150), nullable=False)
    address = Column(Text, nullable=True)
    state = Column(String(80), nullable=True)
    gstin = Column(String(30), nullable=True)
    phone = Column(String(40), nullable=True, default="")
    rate_per_sqm = Column(Float, nullable=True)
    total_rate = Column(Float, nullable=True)
    felt_code = Column(String(80), nullable=True)
    product_rates = Column(JSON, default=list, nullable=False)
    is_deleted = Column(Boolean, default=False, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class Order(Base):
    __tablename__ = "orders"

    id = Column(String(64), primary_key=True, default=_new_id)
    type = Column(String(20), nullable=False)  # 'Roll' | 'Felt'
    company = Column(String(50), nullable=False)
    customer = Column(String(150), nullable=False)
    address = Column(Text, nullable=True)
    state = Column(String(80), nullable=True)
    gstin = Column(String(30), nullable=True)
    status = Column(String(30), default="PENDING", nullable=False)
    items = Column(JSON, default=list, nullable=False)
    roll_id = Column(String(64), ForeignKey("rolls.id", ondelete="SET NULL"), nullable=True)
    felt_id = Column(String(64), ForeignKey("felts.id", ondelete="SET NULL"), nullable=True)
    code = Column(String(80), nullable=True)
    y = Column(Float, nullable=True)
    x = Column(Float, nullable=True)
    corner = Column(String(10), nullable=True)
    units = Column(Integer, nullable=True)
    rate_per_sqm = Column(Float, nullable=True)
    total_price = Column(Float, default=0.0, nullable=False)
    product_id = Column(String(30), nullable=True)
    date = Column(String(40), nullable=True)
    reversed = Column(Boolean, default=False, nullable=False)
    extra_data = Column(JSON, default=dict, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    fulfilled_at = Column(DateTime(timezone=True), nullable=True)


class Bill(Base):
    __tablename__ = "bills"

    id = Column(String(64), primary_key=True, default=_new_id)
    type = Column(String(20), nullable=False)  # 'Roll' | 'Felt'
    customer = Column(String(150), nullable=False)
    address = Column(Text, nullable=True)
    code = Column(String(80), nullable=True)
    y = Column(Float, nullable=True)
    x = Column(Float, nullable=True)
    rate_per_sqm = Column(Float, nullable=True)
    units = Column(Integer, nullable=True)
    total_price = Column(Float, default=0.0, nullable=False)
    date = Column(String(40), nullable=True)
    order_id = Column(String(64), ForeignKey("orders.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class Quotation(Base):
    __tablename__ = "quotations"

    id = Column(String(64), primary_key=True, default=_new_id)
    company = Column(String(50), nullable=False)
    customer = Column(String(150), nullable=False)
    address = Column(Text, nullable=True)
    state = Column(String(80), nullable=True)
    gstin = Column(String(30), nullable=True)
    items = Column(JSON, default=list, nullable=False)
    total_price = Column(Float, default=0.0, nullable=False)
    date = Column(String(40), nullable=True)
    extra_data = Column(JSON, default=dict, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class Product(Base):
    __tablename__ = "products"

    id = Column(String(64), primary_key=True, default=_new_id)
    name = Column(String(255), nullable=False)
    hsn = Column(String(40), nullable=True, default="")
    category = Column(String(30), nullable=False, default="Roll")  # 'Roll' | 'Felt' | 'Other'
    is_deleted = Column(Boolean, default=False, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class Notification(Base):
    __tablename__ = "notifications"

    id = Column(String(64), primary_key=True, default=_new_id)
    for_role = Column(String(50), nullable=False)
    title = Column(String(200), nullable=False)
    body = Column(Text, nullable=False)
    read = Column(Boolean, default=False, nullable=False)
    timestamp = Column(String(40), nullable=True)
    status = Column(String(30), default="OPEN", nullable=True)
    payload = Column(JSON, default=dict, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
