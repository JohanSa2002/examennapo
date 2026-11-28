"""Panel de administración: CRUD de todos los módulos, validación de pagos y réplicas."""
from dataclasses import dataclass, field as dc_field
from datetime import date

from flask import (Blueprint, abort, current_app, flash, jsonify, redirect, render_template,
                   request, url_for)
from sqlalchemy import String, cast, func, or_, select

from ..forms import (ACTIVITY_FIELDS, USERNAME, Field, client_fields, form_values,
                     parse_form)
from ..models import (CLIENT_TYPES, PROMOTION_KINDS, PROVIDER_CATEGORIES,
                      TRANSACTION_STATUS, Client, Notification, Promotion, Provider,
                      Reservation, Service, Transaction, User, db)
from ..security import require_admin
from ..services import booking, payments
from ..services.booking import BookingError
from .auth import find_user
from .client import delete_activity_for, save_activity_for

bp = Blueprint("admin", __name__, url_prefix="/admin")
bp.before_request(require_admin)

PAGE_SIZE = 20
TOUR_IMAGES = {
    "tour-golfo-chiriqui.jpg": "Golfo de Chiriquí",
    "tour-volcan-hike.jpg": "Sendero Volcán Barú",
    "tour-boquete-coffee.jpg": "Café de Boquete",
    "hero-volcan-baru.jpg": "Volcán Barú al amanecer",
}


def _choices(model, label, blank=None):
    def build():
        rows = db.session.scalars(select(model)).all()
        options = {row.id: label(row) for row in rows}
        ordered = dict(sorted(options.items(), key=lambda pair: pair[1].lower()))
        return ordered
    return build


client_choices = _choices(Client, lambda c: f"{c.full_name} ({c.id_number})")
service_choices = _choices(Service, lambda s: s.name)
provider_choices = _choices(Provider, lambda p: p.name)


# ------------------------------------------------------------------ módulos simples

@dataclass
class Module:
    slug: str
    model: type
    title: str
    singular: str
    icon: str
    fields: object            # función(obj) -> lista de campos
    columns: list             # (encabezado, función(fila) -> texto)
    search: list = dc_field(default_factory=list)
    check: object = None      # función(obj, valores, errores)
    save: object = None       # función(obj, valores)
    blocked: object = None    # función(obj) -> motivo para no eliminar


def _client_form(obj):
    has_user = bool(obj and obj.user)
    return client_fields() + [
        Field("username", "Usuario de acceso", maxlength=60,
              help="Opcional. Permite que el cliente ingrese al sistema."),
        Field("password", "Contraseña de acceso", "password", maxlength=128,
              help="Déjela vacía para no cambiarla." if has_user
              else "Obligatoria si define un usuario."),
    ]


def _client_check(obj, values, errors):
    duplicate = db.session.scalar(select(Client).where(Client.id_number == values.get("id_number")))
    if duplicate and duplicate is not obj:
        errors["id_number"] = "Ya existe un cliente con esta identificación."
    username, password = values.get("username"), values.get("password")
    current = obj.user if obj else None
    if username:
        other = find_user(username)
        if not USERNAME.match(username):
            errors["username"] = "Use letras, números, punto o guion (mínimo 3)."
        elif other and other is not current:
            errors["username"] = "Ese usuario ya existe."
        if not current and not password and "password" not in errors:
            errors["password"] = "Escriba una contraseña para el usuario nuevo."
    elif current:
        errors["username"] = "No puede quedar vacío; elimine el cliente si ya no debe ingresar."
    elif password:
        errors["username"] = "Defina un usuario para esa contraseña."


def _client_save(obj, values):
    username, password = values.pop("username"), values.pop("password")
    for name, value in values.items():
        setattr(obj, name, value)
    if username:
        if obj.user is None:
            obj.user = User(role="client", username=username)
        obj.user.username = username
        if password:
            obj.user.set_password(password)


def _service_check(obj, values, errors):
    if obj is None:
        return
    days = values.get("duration_days")
    if days and any(item.day_number > days for item in obj.itinerary):
        errors["duration_days"] = "El itinerario tiene actividades en días posteriores."


def _promotion_check(obj, values, errors):
    start, end = values.get("start_date"), values.get("end_date")
    if start and end and end < start:
        errors["end_date"] = "Debe ser igual o posterior al inicio."
    if values.get("kind") == "descuento" and values.get("discount_percent") == 0:
        errors["discount_percent"] = "Un descuento debe ser mayor que 0."


def _delete_reason(relation, text):
    return lambda obj: text if getattr(obj, relation) else None


MODULES = {m.slug: m for m in (
    Module(
        "clientes", Client, "Clientes", "cliente", "client", _client_form,
        [("Nombre", lambda c: c.full_name), ("Identificación", lambda c: c.id_number),
         ("Correo", lambda c: c.email), ("Teléfono", lambda c: c.phone or "—"),
         ("Tipo", lambda c: CLIENT_TYPES[c.client_type]),
         ("Acceso", lambda c: c.user.username if c.user else "Sin usuario")],
        [Client.first_name, Client.last_name, Client.id_number, Client.email],
        _client_check, _client_save,
        _delete_reason("reservations", "Tiene reservas registradas. Elimínelas primero.")),
    Module(
        "promociones", Promotion, "Promociones", "promoción", "promo",
        lambda obj: [
            Field("title", "Título", required=True, maxlength=120),
            Field("kind", "Tipo", "select", required=True, choices=PROMOTION_KINDS,
                  default="descuento"),
            Field("discount_percent", "Descuento (%)", "int", required=True, min=0, max=90,
                  default=10),
            Field("service_id", "Gira", "select", choices=service_choices,
                  help="Vacío: aplica a todas las giras."),
            Field("start_date", "Desde", "date", required=True, default=date.today),
            Field("end_date", "Hasta", "date", required=True, default=date.today),
            Field("description", "Descripción", "textarea", wide=True),
            Field("active", "Activa", "checkbox", default=True),
        ],
        [("Título", lambda p: p.title), ("Tipo", lambda p: PROMOTION_KINDS[p.kind]),
         ("Descuento", lambda p: f"{p.discount_percent}%"),
         ("Gira", lambda p: p.service.name if p.service else "Todas"),
         ("Vigencia", lambda p: f"{p.start_date:%d/%m/%Y} – {p.end_date:%d/%m/%Y}"),
         ("Activa", lambda p: "Sí" if p.active else "No")],
        [Promotion.title, Promotion.description], _promotion_check),
    Module(
        "proveedores", Provider, "Proveedores", "proveedor", "provider",
        lambda obj: [
            Field("name", "Nombre o empresa", required=True, maxlength=120),
            Field("category", "Categoría", "select", required=True,
                  choices=PROVIDER_CATEGORIES, default="insumos"),
            Field("contact_name", "Persona de contacto", maxlength=120),
            Field("phone", "Teléfono", "tel", maxlength=30),
            Field("email", "Correo", "email", maxlength=120),
            Field("address", "Dirección", maxlength=200),
            Field("notes", "Insumos o logística que ofrece", "textarea", wide=True),
            Field("active", "Activo", "checkbox", default=True),
        ],
        [("Nombre", lambda p: p.name), ("Categoría", lambda p: PROVIDER_CATEGORIES[p.category]),
         ("Contacto", lambda p: p.contact_name or "—"), ("Teléfono", lambda p: p.phone or "—"),
         ("Correo", lambda p: p.email or "—"),
         ("Activo", lambda p: "Sí" if p.active else "No")],
        [Provider.name, Provider.contact_name, Provider.email]),
    Module(
        "servicios", Service, "Servicios (giras)", "servicio", "service",
        lambda obj: [
            Field("name", "Nombre de la gira", required=True, maxlength=120),
            Field("location", "Lugar", required=True, maxlength=120),
            Field("price", "Precio por persona (B/.)", "money", required=True),
            Field("capacity", "Cupo por día", "int", required=True, min=1, max=500,
                  default=12),
            Field("duration_days", "Duración (días)", "int", required=True, min=1,
                  max=booking.MAX_DURATION_DAYS, default=1),
            Field("duration_hours", "Horas por día", "int", required=True, min=1, max=24,
                  default=8),
            Field("provider_id", "Proveedor", "select", choices=provider_choices),
            Field("image", "Imagen", "select", choices=TOUR_IMAGES),
            Field("description", "Descripción", "textarea", required=True, wide=True),
            Field("active", "Disponible para reservar", "checkbox", default=True),
        ],
        [("Gira", lambda s: s.name), ("Lugar", lambda s: s.location),
         ("Precio", lambda s: f"B/. {s.price:,.2f}"),
         ("Duración", lambda s: s.duration_label), ("Cupo", lambda s: s.capacity),
         ("Disponible", lambda s: "Sí" if s.active else "No")],
        [Service.name, Service.location], _service_check, None,
        _delete_reason("reservations",
                       "Tiene reservas registradas. Márquela como no disponible.")),
)}


def _module(slug) -> Module:
    return MODULES.get(slug) or abort(404)


def _search(statement, columns, term):
    if term and columns:
        statement = statement.where(or_(
            *[cast(c, String).icontains(term, autoescape=True) for c in columns]))
    return statement


def _paginate(statement):
    return db.paginate(statement, per_page=PAGE_SIZE, error_out=False)


@bp.get("/<any(clientes,promociones,proveedores,servicios):slug>")
def module_list(slug):
    module = _module(slug)
    term = request.args.get("q", "").strip()[:80]
    statement = _search(select(module.model), module.search, term).order_by(
        module.model.id.desc())
    return render_template("admin/list.html", module=module, page=_paginate(statement),
                           search=term)


@bp.route("/<any(clientes,promociones,proveedores,servicios):slug>/nuevo",
          methods=["GET", "POST"])
@bp.route("/<any(clientes,promociones,proveedores,servicios):slug>/<int:record_id>",
          methods=["GET", "POST"])
def module_form(slug, record_id=None):
    module = _module(slug)
    obj = db.get_or_404(module.model, record_id) if record_id else None
    fields = module.fields(obj)
    errors = {}
    if request.method == "POST":
        values, errors = parse_form(fields, request.form)
        if module.check:
            module.check(obj, values, errors)
        if not errors:
            target = obj or module.model()
            with db.session.no_autoflush:
                if module.save:
                    module.save(target, values)
                else:
                    for name, value in values.items():
                        setattr(target, name, value)
                db.session.add(target)
            db.session.commit()
            flash(f"Se guardó: {module.singular}.", "success")
            if module.slug == "servicios" and obj is None:
                return redirect(url_for("admin.module_form", slug=slug, record_id=target.id))
            return redirect(url_for("admin.module_list", slug=slug))
    submitted = request.form if request.method == "POST" else None
    values = form_values(fields, obj, submitted)
    if submitted is None and slug == "clientes" and obj and obj.user:
        values["username"] = obj.user.username
    return render_template(
        "admin/form.html", module=module, obj=obj, fields=fields, values=values,
        errors=errors, activity_fields=ACTIVITY_FIELDS,
        activity_defaults=form_values(ACTIVITY_FIELDS))


@bp.post("/<any(clientes,promociones,proveedores,servicios):slug>/<int:record_id>/eliminar")
def module_delete(slug, record_id):
    module = _module(slug)
    obj = db.get_or_404(module.model, record_id)
    reason = module.blocked(obj) if module.blocked else None
    if reason:
        flash(f"No se puede eliminar. {reason}", "error")
    else:
        db.session.delete(obj)
        db.session.commit()
        flash(f"Se eliminó: {module.singular}.", "success")
    return redirect(url_for("admin.module_list", slug=slug))


@bp.post("/servicios/<int:service_id>/itinerario")
@bp.post("/servicios/<int:service_id>/itinerario/<int:item_id>")
def service_activity(service_id, item_id=None):
    service = db.get_or_404(Service, service_id)
    save_activity_for(service, item_id)
    return redirect(url_for("admin.module_form", slug="servicios", record_id=service.id)
                    + "#itinerario")


@bp.post("/servicios/<int:service_id>/itinerario/<int:item_id>/eliminar")
def service_activity_delete(service_id, item_id):
    service = db.get_or_404(Service, service_id)
    delete_activity_for(service, item_id)
    return redirect(url_for("admin.module_form", slug="servicios", record_id=service.id)
                    + "#itinerario")


# ------------------------------------------------------------------ panel

def _summary():
    def count(model, *where):
        return db.session.scalar(select(func.count()).select_from(model).where(*where))

    income = sum((t.amount for t in db.session.scalars(
        select(Transaction).where(Transaction.status == "aprobada"))), 0)
    return {
        "clientes": count(Client),
        "servicios": count(Service, Service.active.is_(True)),
        "proveedores": count(Provider),
        "promociones": count(Promotion, Promotion.active.is_(True),
                             Promotion.end_date >= date.today()),
        "reservas": count(Reservation, Reservation.status != "cancelada"),
        "por_validar": count(Transaction, Transaction.status == "en_revision"),
        "ingresos": f"B/. {income:,.2f}",
    }


@bp.get("/")
def dashboard():
    pending = db.session.scalars(
        select(Transaction).where(Transaction.status == "en_revision")
        .order_by(Transaction.id)).all()
    upcoming = db.session.scalars(
        select(Reservation).where(Reservation.status != "cancelada",
                                  Reservation.start_date >= date.today())
        .order_by(Reservation.start_date).limit(8)).all()
    return render_template("admin/dashboard.html", summary=_summary(), pending=pending,
                           upcoming=upcoming)


@bp.get("/api/resumen")
def api_summary():
    return jsonify(_summary())


# ------------------------------------------------------------------ reservas

def _reservation_fields():
    return [
        Field("client_id", "Cliente", "select", required=True, choices=client_choices),
        Field("service_id", "Gira", "select", required=True, choices=service_choices),
        Field("start_date", "Fecha de inicio", "date", required=True, default=date.today),
        Field("people", "Personas", "int", required=True, min=1, default=2),
        Field("duration_days", "Duración (días)", "int", min=1,
              max=booking.MAX_DURATION_DAYS, help="Vacío: duración de la gira."),
        Field("duration_hours", "Horas por día", "int", min=1, max=24,
              help="Vacío: horas de la gira."),
        Field("notes", "Notas", "textarea", wide=True),
    ]


@bp.get("/reservas")
def reservations():
    term = request.args.get("q", "").strip()[:80]
    statement = select(Reservation).join(Client).join(Service)
    statement = _search(statement, [Reservation.code, Client.first_name, Client.last_name,
                                    Service.name, Reservation.status], term)
    return render_template(
        "admin/reservations.html",
        page=_paginate(statement.order_by(Reservation.id.desc())), search=term)


@bp.route("/reservas/nueva", methods=["GET", "POST"])
@bp.route("/reservas/<int:reservation_id>", methods=["GET", "POST"])
def reservation_form(reservation_id=None):
    obj = db.get_or_404(Reservation, reservation_id) if reservation_id else None
    fields = _reservation_fields()
    errors = {}
    if request.method == "POST":
        if obj and obj.status in ("pagada", "en_revision"):
            flash("La reserva tiene un pago en curso o aprobado y no puede modificarse.",
                  "error")
            return redirect(url_for("admin.reservation_form", reservation_id=obj.id))
        values, errors = parse_form(fields, request.form)
        if not errors:
            service = db.session.get(Service, values["service_id"])
            try:
                target = obj or Reservation()
                booking.save_reservation(
                    target, client=db.session.get(Client, values["client_id"]),
                    service=service, start_date=values["start_date"], people=values["people"],
                    days=values["duration_days"] or service.duration_days,
                    hours=values["duration_hours"] or service.duration_hours,
                    notes=values["notes"], allow_past=True)
                db.session.commit()
                for transaction in target.transactions:
                    payments.write_json(transaction)
                flash("Reserva guardada.", "success")
                return redirect(url_for("admin.reservation_form", reservation_id=target.id))
            except BookingError as error:
                db.session.rollback()
                flash(str(error), "error")
    submitted = request.form if request.method == "POST" else None
    return render_template(
        "admin/reservation_form.html", reservation=obj, fields=fields, errors=errors,
        values=form_values(fields, obj, submitted), activity_fields=ACTIVITY_FIELDS,
        activity_defaults=form_values(ACTIVITY_FIELDS))


@bp.post("/reservas/<int:reservation_id>/<any(cancelar,reactivar,eliminar):action>")
def reservation_action(reservation_id, action):
    reservation = db.get_or_404(Reservation, reservation_id)
    if action == "eliminar":
        db.session.delete(reservation)
        db.session.commit()
        flash("Reserva eliminada.", "success")
        return redirect(url_for("admin.reservations"))
    if action == "cancelar":
        payments.cancel_reservation(reservation)
    elif reservation.status == "cancelada":
        free = reservation.service.capacity - booking.seats_taken(
            reservation.service_id, reservation.start_date, reservation.duration_days,
            reservation.id)
        if reservation.people > free:
            flash("Ya no hay cupo para esas fechas.", "error")
            return redirect(url_for("admin.reservation_form", reservation_id=reservation.id))
        reservation.status = "pendiente"
        payments.sync_reservation_status(reservation)
    db.session.commit()
    for transaction in reservation.transactions:
        payments.write_json(transaction)
    flash("Reserva actualizada.", "success")
    return redirect(url_for("admin.reservation_form", reservation_id=reservation.id))


@bp.post("/reservas/<int:reservation_id>/itinerario")
@bp.post("/reservas/<int:reservation_id>/itinerario/<int:item_id>")
def reservation_activity(reservation_id, item_id=None):
    reservation = db.get_or_404(Reservation, reservation_id)
    save_activity_for(reservation, item_id)
    return redirect(url_for("admin.reservation_form", reservation_id=reservation.id)
                    + "#itinerario")


@bp.post("/reservas/<int:reservation_id>/itinerario/<int:item_id>/eliminar")
def reservation_activity_delete(reservation_id, item_id):
    reservation = db.get_or_404(Reservation, reservation_id)
    delete_activity_for(reservation, item_id)
    return redirect(url_for("admin.reservation_form", reservation_id=reservation.id)
                    + "#itinerario")


# ------------------------------------------------------------------ transacciones

@bp.get("/transacciones")
def transactions():
    term = request.args.get("q", "").strip()[:80]
    statement = select(Transaction).join(Reservation).join(Client)
    statement = _search(statement, [Transaction.code, Transaction.reference,
                                    Transaction.status, Reservation.code,
                                    Client.first_name, Client.last_name], term)
    return render_template(
        "admin/transactions.html",
        page=_paginate(statement.order_by(Transaction.id.desc())), search=term)


@bp.route("/transacciones/nueva", methods=["GET", "POST"])
def transaction_new():
    def payable():
        rows = db.session.scalars(
            select(Reservation).where(Reservation.status == "pendiente")).all()
        return {r.id: f"{r.code} · {r.client.full_name} · B/. {r.total:,.2f}"
                for r in rows if not r.open_transaction}

    fields = [
        Field("reservation_id", "Reserva pendiente de pago", "select", required=True,
              choices=payable, wide=True),
        Field("payer_phone", "Teléfono del pagador", "tel", maxlength=30),
        Field("reference", "Referencia Yappy", maxlength=60),
    ]
    errors = {}
    if request.method == "POST":
        values, errors = parse_form(fields, request.form)
        if not errors:
            reservation = db.session.get(Reservation, values["reservation_id"])
            try:
                transaction = payments.start_payment(reservation, values["payer_phone"])
                transaction.reference = values["reference"]
                payments.publish(transaction, "Pago generado")
                flash("Transacción creada.", "success")
                return redirect(url_for("admin.transaction", transaction_id=transaction.id))
            except BookingError as error:
                db.session.rollback()
                flash(str(error), "error")
    submitted = request.form if request.method == "POST" else None
    return render_template("admin/transaction_new.html", fields=fields, errors=errors,
                           values=form_values(fields, submitted=submitted))


def _transaction_fields():
    return [
        Field("amount", "Monto (B/.)", "money", required=True),
        Field("status", "Estado", "select", required=True, choices=TRANSACTION_STATUS),
        Field("payer_phone", "Teléfono del pagador", "tel", maxlength=30),
        Field("reference", "Referencia Yappy", maxlength=60),
        Field("review_note", "Nota para el cliente", maxlength=300, wide=True),
    ]


@bp.route("/transacciones/<int:transaction_id>", methods=["GET", "POST"])
def transaction(transaction_id):
    obj = db.get_or_404(Transaction, transaction_id)
    fields = _transaction_fields()
    errors = {}
    if request.method == "POST":
        values, errors = parse_form(fields, request.form)
        proof = request.files.get("proof")
        if not errors:
            try:
                previous = obj.status
                obj.amount = values["amount"]
                obj.payer_phone = values["payer_phone"]
                obj.reference = values["reference"]
                obj.review_note = values["review_note"]
                if proof and proof.filename:
                    obj.proof_file = payments.save_proof(proof)
                if values["status"] != previous:
                    payments.set_status(obj, values["status"], values["review_note"])
                    payments.publish(obj, "Estado de su pago actualizado")
                else:
                    db.session.commit()
                    payments.write_json(obj)
                flash("Transacción guardada.", "success")
                return redirect(url_for("admin.transaction", transaction_id=obj.id))
            except BookingError as error:
                db.session.rollback()
                flash(str(error), "error")
    submitted = request.form if request.method == "POST" else None
    return render_template("admin/transaction.html", transaction=obj, fields=fields,
                           errors=errors, values=form_values(fields, obj, submitted))


@bp.post("/transacciones/<int:transaction_id>/<any(aprobar,rechazar):action>")
def transaction_review(transaction_id, action):
    obj = db.get_or_404(Transaction, transaction_id)
    note = request.form.get("review_note", "").strip()[:300] or None
    if obj.status != "en_revision":
        flash("Solo se validan pagos que están en revisión.", "error")
    elif action == "rechazar" and not note:
        flash("Explique al cliente por qué se rechaza el pago.", "error")
    else:
        try:
            approved = action == "aprobar"
            payments.set_status(obj, "aprobada" if approved else "rechazada", note)
            payments.publish(obj, "Pago aprobado: reserva confirmada" if approved
                             else "Pago rechazado")
            flash("Pago aprobado." if approved else "Pago rechazado.", "success")
        except BookingError as error:
            db.session.rollback()
            flash(str(error), "error")
    return redirect(url_for("admin.transaction", transaction_id=obj.id))


@bp.post("/transacciones/<int:transaction_id>/eliminar")
def transaction_delete(transaction_id):
    obj = db.get_or_404(Transaction, transaction_id)
    payments.sync_reservation_status(obj.reservation, ignore=obj)
    db.session.delete(obj)
    db.session.commit()
    flash("Transacción eliminada. El archivo JSON se conserva como respaldo.", "success")
    return redirect(url_for("admin.transactions"))


@bp.get("/notificaciones")
def notifications():
    return render_template(
        "admin/notifications.html",
        page=_paginate(select(Notification).order_by(Notification.id.desc())))


# ------------------------------------------------------------------ replicación

@bp.get("/replicacion")
def replication():
    return render_template("admin/replication.html",
                           status=current_app.extensions["replication"].status())


@bp.get("/api/replicacion")
def api_replication():
    return jsonify(current_app.extensions["replication"].status())


@bp.post("/replicacion/<any(sincronizar,resincronizar):action>")
def replication_run(action):
    manager = current_app.extensions["replication"]
    if not manager.targets:
        flash("Configure SUPABASE_DB_URL o MONGO_URI en el archivo .env.", "info")
    else:
        if action == "sincronizar":
            manager.sync_once()
        else:
            manager.full_resync()
        db.session.expire_all()
        errors = [r["error"] for r in manager.status()["replicas"] if r["error"]]
        if errors:
            flash("Alguna réplica falló. Revise el detalle abajo.", "error")
        else:
            flash("Réplicas al día.", "success")
    return redirect(url_for("admin.replication"))
