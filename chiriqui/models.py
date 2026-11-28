"""Modelo de datos de la base de datos de origen."""
from datetime import date, datetime, timezone
from decimal import Decimal

from flask_sqlalchemy import SQLAlchemy
from sqlalchemy.types import Integer, Numeric, TypeDecorator
from werkzeug.security import check_password_hash, generate_password_hash

db = SQLAlchemy()


def now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Money(TypeDecorator):
    """Dinero exacto: NUMERIC(10,2) en PostgreSQL y centavos enteros en SQLite."""

    impl = Numeric(10, 2)
    cache_ok = True

    def load_dialect_impl(self, dialect):
        if dialect.name == "sqlite":
            return dialect.type_descriptor(Integer())
        return dialect.type_descriptor(Numeric(10, 2))

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        value = Decimal(str(value)).quantize(Decimal("0.01"))
        return int(value * 100) if dialect.name == "sqlite" else value

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        if dialect.name == "sqlite":
            return (Decimal(value) / 100).quantize(Decimal("0.01"))
        return Decimal(value)


class Timestamped:
    created_at = db.Column(db.DateTime, nullable=False, default=now)
    updated_at = db.Column(db.DateTime, nullable=False, default=now, onupdate=now)


# Etiquetas (valor almacenado -> texto visible)
CLIENT_TYPES = {"nuevo": "Nuevo", "frecuente": "Frecuente"}
PROMOTION_KINDS = {"descuento": "Descuento", "evento": "Evento especial"}
PROVIDER_CATEGORIES = {
    "insumos": "Insumos",
    "logistica": "Logística",
    "transporte": "Transporte",
    "hospedaje": "Hospedaje",
    "alimentacion": "Alimentación",
}
RESERVATION_STATUS = {
    "pendiente": "Pendiente de pago",
    "en_revision": "Pago en revisión",
    "pagada": "Pagada",
    "cancelada": "Cancelada",
}
TRANSACTION_STATUS = {
    "pendiente": "Esperando captura",
    "en_revision": "En revisión",
    "aprobada": "Aprobada",
    "rechazada": "Rechazada",
}


class Client(db.Model, Timestamped):
    __tablename__ = "clients"
    id = db.Column(db.Integer, primary_key=True)
    first_name = db.Column(db.String(80), nullable=False)
    last_name = db.Column(db.String(80), nullable=False)
    id_number = db.Column(db.String(30), nullable=False, unique=True)
    email = db.Column(db.String(120), nullable=False)
    phone = db.Column(db.String(30))
    client_type = db.Column(db.String(20), nullable=False, default="nuevo")
    address = db.Column(db.String(200))
    notes = db.Column(db.Text)

    reservations = db.relationship("Reservation", back_populates="client")
    user = db.relationship("User", back_populates="client", uselist=False,
                           cascade="all, delete")

    @property
    def full_name(self):
        return f"{self.first_name} {self.last_name}"


class User(db.Model, Timestamped):
    __tablename__ = "users"
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(60), nullable=False, unique=True)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(10), nullable=False, default="client")
    client_id = db.Column(db.Integer, db.ForeignKey("clients.id", ondelete="CASCADE"), unique=True)

    client = db.relationship("Client", back_populates="user")

    def set_password(self, password: str):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password: str) -> bool:
        return check_password_hash(self.password_hash, password)

    @property
    def is_admin(self):
        return self.role == "admin"


class Provider(db.Model, Timestamped):
    __tablename__ = "providers"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    category = db.Column(db.String(30), nullable=False, default="insumos")
    contact_name = db.Column(db.String(120))
    phone = db.Column(db.String(30))
    email = db.Column(db.String(120))
    address = db.Column(db.String(200))
    notes = db.Column(db.Text)
    active = db.Column(db.Boolean, nullable=False, default=True)

    services = db.relationship("Service", back_populates="provider")


class Service(db.Model, Timestamped):
    __tablename__ = "services"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    description = db.Column(db.Text, nullable=False)
    location = db.Column(db.String(120), nullable=False)
    price = db.Column(Money, nullable=False)  # por persona
    duration_days = db.Column(db.Integer, nullable=False, default=1)
    duration_hours = db.Column(db.Integer, nullable=False, default=8)  # horas por día
    capacity = db.Column(db.Integer, nullable=False, default=12)
    image = db.Column(db.String(120))
    provider_id = db.Column(db.Integer, db.ForeignKey("providers.id", ondelete="SET NULL"))
    active = db.Column(db.Boolean, nullable=False, default=True)

    provider = db.relationship("Provider", back_populates="services")
    reservations = db.relationship("Reservation", back_populates="service")
    itinerary = db.relationship(
        "ItineraryItem", back_populates="service", cascade="all, delete",
        order_by="ItineraryItem.day_number, ItineraryItem.start_time")
    promotions = db.relationship("Promotion", back_populates="service", cascade="all, delete")

    @property
    def duration_label(self):
        days = f"{self.duration_days} día{'s' if self.duration_days != 1 else ''}"
        return f"{days} · {self.duration_hours} h por día"


class Promotion(db.Model, Timestamped):
    __tablename__ = "promotions"
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(120), nullable=False)
    description = db.Column(db.Text)
    kind = db.Column(db.String(20), nullable=False, default="descuento")
    discount_percent = db.Column(db.Integer, nullable=False, default=0)
    start_date = db.Column(db.Date, nullable=False, default=date.today)
    end_date = db.Column(db.Date, nullable=False, default=date.today)
    service_id = db.Column(db.Integer, db.ForeignKey("services.id", ondelete="CASCADE"))
    active = db.Column(db.Boolean, nullable=False, default=True)

    service = db.relationship("Service", back_populates="promotions")
    reservations = db.relationship("Reservation", back_populates="promotion")

    def applies_to(self, service_id: int, on: date) -> bool:
        return (self.active and self.start_date <= on <= self.end_date
                and self.service_id in (None, service_id))


class Reservation(db.Model, Timestamped):
    __tablename__ = "reservations"
    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(20), nullable=False, unique=True)
    client_id = db.Column(db.Integer, db.ForeignKey("clients.id"), nullable=False)
    service_id = db.Column(db.Integer, db.ForeignKey("services.id"), nullable=False)
    promotion_id = db.Column(db.Integer, db.ForeignKey("promotions.id", ondelete="SET NULL"))
    start_date = db.Column(db.Date, nullable=False)
    duration_days = db.Column(db.Integer, nullable=False)
    duration_hours = db.Column(db.Integer, nullable=False)
    people = db.Column(db.Integer, nullable=False, default=1)
    unit_price = db.Column(Money, nullable=False)
    discount = db.Column(Money, nullable=False, default=0)
    total = db.Column(Money, nullable=False)
    status = db.Column(db.String(20), nullable=False, default="pendiente")
    notes = db.Column(db.Text)

    client = db.relationship("Client", back_populates="reservations")
    service = db.relationship("Service", back_populates="reservations")
    promotion = db.relationship("Promotion", back_populates="reservations")
    itinerary = db.relationship(
        "ItineraryItem", back_populates="reservation", cascade="all, delete",
        order_by="ItineraryItem.day_number, ItineraryItem.start_time")
    transactions = db.relationship(
        "Transaction", back_populates="reservation", cascade="all, delete",
        order_by="Transaction.id")

    @property
    def end_date(self):
        return date.fromordinal(self.start_date.toordinal() + self.duration_days - 1)

    @property
    def open_transaction(self):
        """Transacción vigente (no rechazada), si existe."""
        return next((t for t in reversed(self.transactions) if t.status != "rechazada"), None)


class ItineraryItem(db.Model, Timestamped):
    """Actividad del itinerario diario: plantilla de un servicio o parte de una reserva."""

    __tablename__ = "itinerary_items"
    id = db.Column(db.Integer, primary_key=True)
    service_id = db.Column(db.Integer, db.ForeignKey("services.id", ondelete="CASCADE"))
    reservation_id = db.Column(db.Integer, db.ForeignKey("reservations.id", ondelete="CASCADE"))
    day_number = db.Column(db.Integer, nullable=False, default=1)
    start_time = db.Column(db.Time, nullable=False)
    end_time = db.Column(db.Time, nullable=False)
    title = db.Column(db.String(120), nullable=False)
    description = db.Column(db.String(300))

    service = db.relationship("Service", back_populates="itinerary")
    reservation = db.relationship("Reservation", back_populates="itinerary")


class Transaction(db.Model, Timestamped):
    __tablename__ = "transactions"
    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(20), nullable=False, unique=True)
    reservation_id = db.Column(
        db.Integer, db.ForeignKey("reservations.id", ondelete="CASCADE"), nullable=False)
    amount = db.Column(Money, nullable=False)
    method = db.Column(db.String(20), nullable=False, default="yappy")
    payer_phone = db.Column(db.String(30))
    reference = db.Column(db.String(60))
    status = db.Column(db.String(20), nullable=False, default="pendiente")
    proof_file = db.Column(db.String(80))
    reviewed_at = db.Column(db.DateTime)
    review_note = db.Column(db.String(300))

    reservation = db.relationship("Reservation", back_populates="transactions")
    notifications = db.relationship(
        "Notification", back_populates="transaction", cascade="all, delete")


class Notification(db.Model, Timestamped):
    __tablename__ = "notifications"
    id = db.Column(db.Integer, primary_key=True)
    transaction_id = db.Column(
        db.Integer, db.ForeignKey("transactions.id", ondelete="CASCADE"), nullable=False)
    recipient = db.Column(db.String(120), nullable=False)
    subject = db.Column(db.String(200), nullable=False)
    status = db.Column(db.String(20), nullable=False)  # enviado | simulado | fallido
    detail = db.Column(db.String(300))

    transaction = db.relationship("Transaction", back_populates="notifications")


#: Modelos que se replican a las bases secundarias, en orden de dependencia.
REPLICATED_MODELS = (
    Client, User, Provider, Service, Promotion, Reservation,
    ItineraryItem, Transaction, Notification,
)
#: Columnas que nunca salen de la base de origen.
PRIVATE_COLUMNS = {"users": {"password_hash"}}


class ReplicationLog(db.Model):
    """Bitácora de cambios (outbox). Se escribe en la misma transacción que el cambio."""

    __tablename__ = "replication_log"
    __table_args__ = {"sqlite_autoincrement": True}
    id = db.Column(db.Integer, primary_key=True)
    table_name = db.Column(db.String(60), nullable=False)
    record_id = db.Column(db.Integer, nullable=False)
    operation = db.Column(db.String(10), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=now)


class ReplicationState(db.Model):
    """Hasta dónde llegó cada réplica."""

    __tablename__ = "replication_state"
    target = db.Column(db.String(20), primary_key=True)
    last_log_id = db.Column(db.Integer, nullable=False, default=0)
    last_success_at = db.Column(db.DateTime)
    last_error = db.Column(db.String(500))
