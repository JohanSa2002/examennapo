"""Reglas de reservas: precios, cupos, promociones e itinerario diario."""
import secrets
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import select

from ..models import ItineraryItem, Promotion, Reservation, db

MAX_DURATION_DAYS = 30


class BookingError(ValueError):
    """Error con un mensaje apto para mostrar al usuario."""


def new_code(prefix: str) -> str:
    return f"{prefix}-{secrets.token_hex(4).upper()}"


def best_promotion(service_id: int, on: date):
    promotions = db.session.scalars(select(Promotion).where(Promotion.active.is_(True))).all()
    valid = [p for p in promotions if p.applies_to(service_id, on) and p.discount_percent > 0]
    return max(valid, key=lambda p: p.discount_percent, default=None)


def seats_taken(service_id: int, start: date, days: int, exclude_id=None) -> int:
    """Máximo de personas ya reservadas en algún día del rango."""
    reservations = db.session.scalars(select(Reservation).where(
        Reservation.service_id == service_id, Reservation.status != "cancelada")).all()
    peak = 0
    for offset in range(days):
        day = start + timedelta(days=offset)
        peak = max(peak, sum(r.people for r in reservations
                             if r.id != exclude_id and r.start_date <= day <= r.end_date))
    return peak


def quote(service, people: int, days: int, promotion=None):
    """Precio por persona (por la duración base), proporcional si la gira se alarga."""
    unit = (service.price * days / service.duration_days).quantize(Decimal("0.01"))
    subtotal = unit * people
    percent = promotion.discount_percent if promotion else 0
    discount = (subtotal * percent / 100).quantize(Decimal("0.01"))
    return unit, discount, subtotal - discount


def save_reservation(reservation, *, client, service, start_date, people, days, hours,
                     notes=None, allow_past=False):
    """Crea o actualiza una reserva validando fecha, cupo y duración."""
    creating = reservation.id is None
    if not service.active and (creating or reservation.service_id != service.id):
        raise BookingError("Esta gira no está disponible.")
    if not allow_past and start_date < date.today():
        raise BookingError("La fecha de la gira no puede estar en el pasado.")
    if people < 1:
        raise BookingError("Indique al menos una persona.")
    if not 1 <= days <= MAX_DURATION_DAYS:
        raise BookingError(f"La duración debe estar entre 1 y {MAX_DURATION_DAYS} días.")
    if not 1 <= hours <= 24:
        raise BookingError("Las horas por día deben estar entre 1 y 24.")
    free = service.capacity - seats_taken(service.id, start_date, days, reservation.id)
    if people > free:
        raise BookingError(f"Solo quedan {max(free, 0)} cupos para esas fechas.")
    service_changed = not creating and reservation.service_id != service.id
    # Al cambiar de gira el itinerario se reemplaza, así que no hay nada que proteger.
    if not creating and not service_changed:
        if any(item.day_number > days for item in reservation.itinerary):
            raise BookingError("Hay actividades del itinerario en días que quedarían fuera. "
                               "Muévalas o elimínelas primero.")

    promotion = best_promotion(service.id, start_date)
    unit, discount, total = quote(service, people, days, promotion)

    with db.session.no_autoflush:  # no guardar a medio llenar
        reservation.client = client
        reservation.service = service
        reservation.promotion = promotion
        reservation.start_date = start_date
        reservation.people = people
        reservation.duration_days = days
        reservation.duration_hours = hours
        reservation.unit_price = unit
        reservation.discount = discount
        reservation.total = total
        reservation.notes = notes
        if creating:
            reservation.code = new_code("RES")
            reservation.status = "pendiente"
            db.session.add(reservation)
        if creating or service_changed:
            _copy_itinerary(reservation, service, days)

        for transaction in reservation.transactions:
            if transaction.status == "pendiente":
                transaction.amount = total
    return reservation


def _copy_itinerary(reservation, service, days):
    for item in list(reservation.itinerary):
        reservation.itinerary.remove(item)
        db.session.delete(item)
    for item in service.itinerary:
        if item.day_number <= days:
            reservation.itinerary.append(ItineraryItem(
                day_number=item.day_number, start_time=item.start_time,
                end_time=item.end_time, title=item.title, description=item.description))


def validate_activity(values, owner, item=None):
    """Valida una actividad contra la duración y el resto del itinerario."""
    if not 1 <= values["day_number"] <= owner.duration_days:
        raise BookingError(f"El día debe estar entre 1 y {owner.duration_days}.")
    if values["end_time"] <= values["start_time"]:
        raise BookingError("La hora de fin debe ser posterior a la de inicio.")
    for other in owner.itinerary:
        if (other is not item and other.day_number == values["day_number"]
                and values["start_time"] < other.end_time
                and other.start_time < values["end_time"]):
            raise BookingError(f"Se cruza con «{other.title}» ese mismo día.")
