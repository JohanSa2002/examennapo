"""Portal del cliente: reservar, organizar el itinerario y pagar."""
from datetime import date, timedelta

from flask import (Blueprint, abort, flash, g, redirect, render_template, request,
                   send_file, url_for)
from sqlalchemy import select

from ..forms import ACTIVITY_FIELDS, Field, form_values, parse_form
from ..models import ItineraryItem, Reservation, Service, Transaction, db
from ..security import client_required, login_required
from ..services import booking, payments
from ..services.booking import BookingError

bp = Blueprint("client", __name__)


def booking_fields(service):
    return [
        Field("start_date", "Fecha de inicio", "date", required=True,
              min=date.today().isoformat(),
              default=lambda: date.today() + timedelta(days=7)),
        Field("people", "Personas", "int", required=True, min=1, max=service.capacity,
              default=2, help=f"Cupo por día: {service.capacity}."),
        Field("duration_days", "Duración (días)", "int", required=True,
              min=service.duration_days, max=booking.MAX_DURATION_DAYS,
              default=service.duration_days,
              help="El precio se ajusta si agrega días."),
        Field("duration_hours", "Horas por día", "int", required=True, min=1, max=24,
              default=service.duration_hours),
        Field("notes", "Comentarios para el equipo", "textarea", wide=True),
    ]


def _own_reservation(reservation_id) -> Reservation:
    reservation = db.get_or_404(Reservation, reservation_id)
    if reservation.client_id != g.user.client_id:
        abort(404)
    return reservation


def _own_transaction(transaction_id) -> Transaction:
    transaction = db.get_or_404(Transaction, transaction_id)
    if transaction.reservation.client_id != g.user.client_id:
        abort(404)
    return transaction


def _editable(reservation):
    if reservation.status != "pendiente":
        abort(403)


@bp.get("/mi")
@client_required
def dashboard():
    reservations = db.session.scalars(
        select(Reservation).where(Reservation.client_id == g.user.client_id)
        .order_by(Reservation.start_date.desc())).all()
    transactions = sorted((t for r in reservations for t in r.transactions),
                          key=lambda t: t.id, reverse=True)
    return render_template("client/dashboard.html", reservations=reservations,
                           transactions=transactions)


def _reservation_form(reservation, service):
    fields = booking_fields(service)
    errors = {}
    if request.method == "POST":
        values, errors = parse_form(fields, request.form)
        if not errors and values["duration_days"] < service.duration_days:
            errors["duration_days"] = f"El mínimo es {service.duration_days}."
        if not errors:
            try:
                target = reservation or Reservation()
                booking.save_reservation(
                    target, client=g.user.client, service=service,
                    start_date=values["start_date"], people=values["people"],
                    days=values["duration_days"], hours=values["duration_hours"],
                    notes=values["notes"])
                db.session.commit()
                flash("Reserva guardada.", "success")
                return redirect(url_for("client.reservation", reservation_id=target.id))
            except BookingError as error:
                db.session.rollback()
                flash(str(error), "error")
    submitted = request.form if request.method == "POST" else None
    return render_template(
        "client/booking.html", service=service, reservation=reservation, fields=fields,
        errors=errors, values=form_values(fields, reservation, submitted),
        promotion=booking.best_promotion(service.id, date.today()))


@bp.route("/mi/reservar/<int:service_id>", methods=["GET", "POST"])
@client_required
def book(service_id):
    service = db.get_or_404(Service, service_id)
    if not service.active:
        abort(404)
    return _reservation_form(None, service)


@bp.route("/mi/reservas/<int:reservation_id>/editar", methods=["GET", "POST"])
@client_required
def edit_reservation(reservation_id):
    reservation = _own_reservation(reservation_id)
    _editable(reservation)
    return _reservation_form(reservation, reservation.service)


@bp.get("/mi/reservas/<int:reservation_id>")
@client_required
def reservation(reservation_id):
    return render_template(
        "client/reservation.html", reservation=_own_reservation(reservation_id),
        activity_fields=ACTIVITY_FIELDS, activity_defaults=form_values(ACTIVITY_FIELDS))


@bp.post("/mi/reservas/<int:reservation_id>/cancelar")
@client_required
def cancel(reservation_id):
    reservation = _own_reservation(reservation_id)
    _editable(reservation)
    payments.cancel_reservation(reservation)
    db.session.commit()
    for transaction in reservation.transactions:
        payments.write_json(transaction)
    flash("Reserva cancelada.", "success")
    return redirect(url_for("client.dashboard"))


# ------------------------------------------------------------------ itinerario

@bp.post("/mi/reservas/<int:reservation_id>/itinerario")
@bp.post("/mi/reservas/<int:reservation_id>/itinerario/<int:item_id>")
@client_required
def save_activity(reservation_id, item_id=None):
    reservation = _own_reservation(reservation_id)
    if reservation.status == "cancelada":
        abort(403)
    save_activity_for(reservation, item_id)
    return redirect(url_for("client.reservation", reservation_id=reservation.id)
                    + "#itinerario")


@bp.post("/mi/reservas/<int:reservation_id>/itinerario/<int:item_id>/eliminar")
@client_required
def delete_activity(reservation_id, item_id):
    reservation = _own_reservation(reservation_id)
    if reservation.status == "cancelada":
        abort(403)
    delete_activity_for(reservation, item_id)
    return redirect(url_for("client.reservation", reservation_id=reservation.id)
                    + "#itinerario")


def _find_activity(owner, item_id) -> ItineraryItem:
    item = next((i for i in owner.itinerary if i.id == item_id), None)
    if item is None:
        abort(404)
    return item


def save_activity_for(owner, item_id=None):
    """Compartido con el panel de administración (servicio o reserva)."""
    item = _find_activity(owner, item_id) if item_id else None
    values, errors = parse_form(ACTIVITY_FIELDS, request.form)
    if errors:
        labels = {f.name: f.label for f in ACTIVITY_FIELDS}
        flash(" ".join(f"{labels[k]}: {v}" for k, v in errors.items()), "error")
        return
    try:
        booking.validate_activity(values, owner, item)
    except BookingError as error:
        flash(str(error), "error")
        return
    if item is None:
        owner.itinerary.append(ItineraryItem(**values))
    else:
        for name, value in values.items():
            setattr(item, name, value)
    db.session.commit()
    flash("Itinerario actualizado.", "success")


def delete_activity_for(owner, item_id):
    item = _find_activity(owner, item_id)
    owner.itinerary.remove(item)
    db.session.delete(item)
    db.session.commit()
    flash("Actividad eliminada.", "success")


# ------------------------------------------------------------------ pagos

@bp.post("/mi/reservas/<int:reservation_id>/pagar")
@client_required
def pay(reservation_id):
    reservation = _own_reservation(reservation_id)
    try:
        existing = reservation.open_transaction
        transaction = payments.start_payment(reservation, g.user.client.phone)
    except BookingError as error:
        flash(str(error), "error")
        return redirect(url_for("client.reservation", reservation_id=reservation.id))
    if existing is None:
        payments.publish(transaction, "Pago generado")
    return redirect(url_for("client.payment", transaction_id=transaction.id))


PROOF_FIELDS = [
    Field("payer_phone", "Teléfono desde el que pagó", "tel", required=True, maxlength=30),
    Field("reference", "Número de confirmación de Yappy", required=True, maxlength=60),
]


@bp.route("/mi/pagos/<int:transaction_id>", methods=["GET", "POST"])
@client_required
def payment(transaction_id):
    transaction = _own_transaction(transaction_id)
    errors = {}
    if request.method == "POST":
        if transaction.status != "pendiente":
            abort(403)
        values, errors = parse_form(PROOF_FIELDS, request.form)
        if not errors:
            try:
                transaction.proof_file = payments.save_proof(request.files.get("proof"))
                transaction.payer_phone = values["payer_phone"]
                transaction.reference = values["reference"]
                payments.set_status(transaction, "en_revision")
                payments.publish(transaction, "Comprobante recibido: pago en revisión")
                flash("Comprobante enviado. Le avisaremos cuando se valide.", "success")
                return redirect(url_for("client.payment", transaction_id=transaction.id))
            except BookingError as error:
                db.session.rollback()
                errors["proof"] = str(error)
    submitted = request.form if request.method == "POST" else None
    return render_template(
        "client/payment.html", transaction=transaction, fields=PROOF_FIELDS, errors=errors,
        values=form_values(PROOF_FIELDS, transaction, submitted))


# ------------------------------------------------------------------ archivos

def _visible_transaction(transaction_id) -> Transaction:
    if g.user.is_admin:
        return db.get_or_404(Transaction, transaction_id)
    return _own_transaction(transaction_id)


@bp.get("/archivos/<int:transaction_id>/comprobante")
@login_required
def proof_file(transaction_id):
    transaction = _visible_transaction(transaction_id)
    if not transaction.proof_file:
        abort(404)
    path = payments._folder("uploads") / transaction.proof_file
    if not path.is_file():
        abort(404)
    return send_file(path.resolve())


@bp.get("/archivos/<int:transaction_id>/json")
@login_required
def json_file(transaction_id):
    transaction = _visible_transaction(transaction_id)
    path = payments.write_json(transaction)
    return send_file(path.resolve(), mimetype="application/json", as_attachment=True,
                     download_name=path.name)
