import io
import json
from email import message_from_bytes

import pytest
from sqlalchemy import func, select

from chiriqui.models import (Client, ItineraryItem, Notification, Promotion, Provider,
                             Reservation, Service, Transaction, User, db)

from .conftest import booking_data, png, register, tour_date


def one(app, model, **where):
    with app.app_context():
        return db.session.scalar(select(model).filter_by(**where))


def total(app, model):
    with app.app_context():
        return db.session.scalar(select(func.count()).select_from(model))


def book(app, customer, service_id=1, **changes):
    response = customer.post(f"/mi/reservar/{service_id}", booking_data(**changes))
    assert response.status_code == 302, response.get_data(as_text=True)
    return int(response.location.rsplit("/", 1)[1])


def pay(customer, reservation_id):
    response = customer.post(f"/mi/reservas/{reservation_id}/pagar")
    assert response.status_code == 302
    return int(response.location.rsplit("/", 1)[1])


def send_proof(customer, transaction_id, content=None, name="captura.png"):
    return customer.post(f"/mi/pagos/{transaction_id}", {
        "payer_phone": "6000-2222", "reference": "YP-12345",
        "proof": (content or png(), name)}, content_type="multipart/form-data")


# ------------------------------------------------------------------ páginas

@pytest.mark.parametrize("url", [
    "/admin/", "/admin/clientes", "/admin/clientes/nuevo", "/admin/clientes/1",
    "/admin/promociones", "/admin/promociones/nuevo", "/admin/promociones/1",
    "/admin/proveedores", "/admin/proveedores/nuevo", "/admin/proveedores/1",
    "/admin/servicios", "/admin/servicios/nuevo", "/admin/servicios/1",
    "/admin/reservas", "/admin/reservas/nueva", "/admin/transacciones",
    "/admin/transacciones/nueva", "/admin/notificaciones", "/admin/replicacion",
    "/admin/api/resumen", "/admin/api/replicacion", "/cuenta", "/giras?q=Boquete",
    "/admin/clientes?q=DEMO"])
def test_admin_pages_render(admin, url):
    assert admin.get(url).status_code == 200


def test_customer_pages_render(app, customer):
    reservation_id = book(app, customer)
    transaction_id = pay(customer, reservation_id)
    for url in ("/mi", "/cuenta", "/mi/reservar/1", f"/mi/reservas/{reservation_id}",
                f"/mi/pagos/{transaction_id}"):
        assert customer.get(url).status_code == 200, url


# ------------------------------------------------------------------ acceso

def test_admin_requires_login_and_role(anonymous, customer):
    assert anonymous.get("/admin/").status_code == 302
    assert customer.get("/admin/").status_code == 403
    assert customer.post("/admin/clientes/1/eliminar").status_code == 403


def test_csrf_is_required(app):
    response = app.test_client().post("/ingresar",
                                      data={"username": "admin", "password": "admin2026"})
    assert response.status_code == 400


def test_login_locks_after_failures(anonymous):
    for _ in range(5):
        assert anonymous.login("admin", "incorrecta").status_code == 200
    assert anonymous.login("admin", "admin2026").status_code == 429


@pytest.mark.parametrize("target", ["https://malo.test", "//malo.test", "/\\malo.test"])
def test_login_never_redirects_outside(anonymous, target):
    response = anonymous.post(f"/ingresar?next={target}",
                              {"username": "admin", "password": "admin2026"})
    assert response.location == "/admin/"


def test_password_is_hashed_and_change_closes_other_sessions(app, admin):
    from .conftest import Browser
    other = Browser(app)
    other.login("admin", "admin2026")
    assert one(app, User, username="admin").password_hash != "admin2026"
    admin.post("/cuenta", {"section": "password", "current_password": "admin2026",
                           "new_password": "otra-clave-2026"})
    assert admin.get("/admin/").status_code == 200
    assert other.get("/admin/").status_code == 302


def test_security_headers(anonymous):
    headers = anonymous.get("/").headers
    assert "default-src 'self'" in headers["Content-Security-Policy"]
    assert headers["X-Frame-Options"] == "DENY"


def test_customers_cannot_see_each_other(app, customer):
    reservation_id = book(app, customer)
    transaction_id = pay(customer, reservation_id)
    send_proof(customer, transaction_id)
    intruder = register(app, "intruso", "8-000-002")
    for url in (f"/mi/reservas/{reservation_id}", f"/mi/pagos/{transaction_id}",
                f"/archivos/{transaction_id}/comprobante", f"/archivos/{transaction_id}/json"):
        assert intruder.get(url).status_code == 404, url
    assert intruder.post(f"/mi/reservas/{reservation_id}/cancelar").status_code == 404


def test_cannot_register_over_existing_client(app, anonymous):
    response = anonymous.post("/registro", {
        "first_name": "A", "last_name": "B", "id_number": "DEMO-001", "email": "a@b.test",
        "username": "nuevo", "password": "clave-segura-1"})
    assert response.status_code == 200
    assert one(app, User, username="nuevo") is None


# ------------------------------------------------------------------ CRUD

def test_client_crud(app, admin):
    data = {"first_name": "Rosa", "last_name": "Quintero", "id_number": "4-111-222",
            "email": "rosa@correo.test", "client_type": "frecuente",
            "username": "rosa", "password": "clave-segura-1"}
    assert admin.post("/admin/clientes/nuevo", data).status_code == 302
    client = one(app, Client, id_number="4-111-222")
    assert one(app, User, client_id=client.id).check_password("clave-segura-1")

    data.update(first_name="Rosa María", password="")
    assert admin.post(f"/admin/clientes/{client.id}", data).status_code == 302
    assert one(app, Client, id=client.id).first_name == "Rosa María"
    assert one(app, User, client_id=client.id).check_password("clave-segura-1")

    admin.post(f"/admin/clientes/{client.id}/eliminar")
    assert one(app, Client, id=client.id) is None
    assert one(app, User, username="rosa") is None


def test_client_validation(app, admin):
    before = total(app, Client)
    response = admin.post("/admin/clientes/nuevo", {
        "first_name": "X", "last_name": "Y", "id_number": "DEMO-001", "email": "no-es-correo",
        "client_type": "otro"})
    assert response.status_code == 200
    assert total(app, Client) == before


def test_provider_service_promotion_crud(app, admin):
    assert admin.post("/admin/proveedores/nuevo", {
        "name": "Hotel Prueba", "category": "hospedaje", "active": "on"}).status_code == 302
    provider = one(app, Provider, name="Hotel Prueba")

    service_data = {"name": "Gira Prueba", "location": "Cerro Punta", "price": "30.50",
                    "capacity": "5", "duration_days": "1", "duration_hours": "4",
                    "provider_id": str(provider.id), "description": "Paseo", "active": "on"}
    assert admin.post("/admin/servicios/nuevo", service_data).status_code == 302
    service = one(app, Service, name="Gira Prueba")
    assert str(service.price) == "30.50"

    admin.post(f"/admin/servicios/{service.id}/itinerario", {
        "day_number": "1", "start_time": "08:00", "end_time": "10:00", "title": "Salida"})
    assert one(app, ItineraryItem, service_id=service.id).title == "Salida"

    assert admin.post("/admin/promociones/nuevo", {
        "title": "Solo prueba", "kind": "descuento", "discount_percent": "20",
        "service_id": str(service.id), "start_date": tour_date(0),
        "end_date": tour_date(30), "active": "on"}).status_code == 302
    assert admin.post("/admin/promociones/nuevo", {
        "title": "Global", "kind": "evento", "discount_percent": "0",
        "start_date": tour_date(0), "end_date": tour_date(1)}).status_code == 302
    assert one(app, Promotion, title="Global").service_id is None

    # Eliminar el proveedor conserva la gira; eliminar la gira borra lo que depende de ella.
    admin.post(f"/admin/proveedores/{provider.id}/eliminar")
    assert one(app, Service, id=service.id).provider_id is None
    admin.post(f"/admin/servicios/{service.id}/eliminar")
    assert one(app, Service, id=service.id) is None
    assert one(app, ItineraryItem, service_id=service.id) is None
    assert one(app, Promotion, title="Solo prueba") is None


def test_cannot_delete_records_in_use(app, admin, customer):
    book(app, customer)
    client = one(app, Client, id_number="8-000-001")
    admin.post(f"/admin/clientes/{client.id}/eliminar")
    admin.post("/admin/servicios/1/eliminar")
    assert one(app, Client, id=client.id) and one(app, Service, id=1)


# ------------------------------------------------------------------ reservas

def test_booking_prices_and_copies_itinerary(app, customer):
    reservation_id = book(app, customer)  # 2 × 65.00 con 10 % de descuento
    with app.app_context():
        reservation = db.session.get(Reservation, reservation_id)
        assert str(reservation.total) == "117.00"
        assert str(reservation.discount) == "13.00"
        assert len(reservation.itinerary) == 4


def test_longer_tour_costs_proportionally(app, customer):
    reservation_id = book(app, customer, duration_days="3", people="1")
    assert str(one(app, Reservation, id=reservation_id).total) == "175.50"


@pytest.mark.parametrize("changes", [
    {"start_date": tour_date(-1)}, {"people": "0"}, {"people": "15"},
    {"duration_days": "31"}, {"duration_hours": "25"}, {"start_date": "ayer"}])
def test_invalid_bookings_are_rejected(app, customer, changes):
    assert customer.post("/mi/reservar/1", booking_data(**changes)).status_code == 200
    assert total(app, Reservation) == 0


def test_capacity_is_shared(app, customer):
    book(app, customer, people="10")
    other = register(app, "segunda", "8-000-003")
    assert other.post("/mi/reservar/1", booking_data(people="5")).status_code == 200
    book(app, other, people="4")


def test_edit_and_cancel(app, customer):
    reservation_id = book(app, customer)
    assert customer.post(f"/mi/reservas/{reservation_id}/editar",
                         booking_data(people="4")).status_code == 302
    assert str(one(app, Reservation, id=reservation_id).total) == "234.00"
    customer.post(f"/mi/reservas/{reservation_id}/cancelar")
    assert one(app, Reservation, id=reservation_id).status == "cancelada"


def test_itinerary_rejects_overlap_and_allows_changes(app, customer):
    reservation_id = book(app, customer)
    base = f"/mi/reservas/{reservation_id}/itinerario"
    overlap = {"day_number": "1", "start_time": "07:30", "end_time": "09:00", "title": "Choque"}
    customer.post(base, overlap)
    assert one(app, ItineraryItem, title="Choque") is None
    customer.post(base, {**overlap, "start_time": "16:00", "end_time": "17:00",
                         "title": "Atardecer"})
    item = one(app, ItineraryItem, title="Atardecer")
    assert item.reservation_id == reservation_id
    customer.post(f"{base}/{item.id}", {
        "day_number": "1", "start_time": "17:00", "end_time": "18:00", "title": "Cena"})
    assert one(app, ItineraryItem, id=item.id).title == "Cena"
    customer.post(f"{base}/{item.id}/eliminar")
    assert one(app, ItineraryItem, id=item.id) is None


def test_admin_reservation_crud(app, admin):
    data = {"client_id": "1", "service_id": "2", "start_date": tour_date(), "people": "2"}
    response = admin.post("/admin/reservas/nueva", data)
    assert response.status_code == 302
    reservation_id = int(response.location.rsplit("/", 1)[1])
    assert one(app, Reservation, id=reservation_id).duration_days == 2
    admin.post(f"/admin/reservas/{reservation_id}", {**data, "service_id": "3"})
    with app.app_context():
        reservation = db.session.get(Reservation, reservation_id)
        assert reservation.service_id == 3 and len(reservation.itinerary) == 3
    admin.post(f"/admin/reservas/{reservation_id}/cancelar")
    admin.post(f"/admin/reservas/{reservation_id}/reactivar")
    assert one(app, Reservation, id=reservation_id).status == "pendiente"
    admin.post(f"/admin/reservas/{reservation_id}/eliminar")
    assert total(app, Reservation) == 0
    assert one(app, ItineraryItem, reservation_id=reservation_id) is None


# ------------------------------------------------------------------ pagos

def test_payment_flow_creates_json_and_mail(app, admin, customer):
    reservation_id = book(app, customer)
    transaction_id = pay(customer, reservation_id)
    assert pay(customer, reservation_id) == transaction_id  # no se duplica
    assert send_proof(customer, transaction_id).status_code == 302

    transaction = one(app, Transaction, id=transaction_id)
    assert transaction.status == "en_revision"
    assert one(app, Reservation, id=reservation_id).status == "en_revision"
    assert customer.get(f"/archivos/{transaction_id}/comprobante").status_code == 200
    assert admin.get(f"/admin/transacciones/{transaction_id}").status_code == 200

    admin.post(f"/admin/transacciones/{transaction_id}/aprobar")
    assert one(app, Reservation, id=reservation_id).status == "pagada"
    assert customer.post(f"/mi/reservas/{reservation_id}/cancelar").status_code == 403

    folder = app.config["INSTANCE_DIR"]
    document = json.loads(
        (folder / "transactions" / f"{transaction.code}.json").read_text(encoding="utf-8"))
    assert document["transaccion"]["estado"] == "aprobada"
    assert document["transaccion"]["monto"] == "117.00"
    assert document["reserva"]["itinerario"]

    mails = [message_from_bytes(p.read_bytes()) for p in (folder / "mail").glob("*.eml")]
    assert {m["To"] for m in mails} == {"viajera@correo.test", "empresa@chiriqui.test"}
    assert len(mails) == 6  # generado, en revisión y aprobado, a cliente y empresa
    assert total(app, Notification) == 6


def test_rejected_payment_can_be_retried(app, admin, customer):
    reservation_id = book(app, customer)
    first = pay(customer, reservation_id)
    send_proof(customer, first)
    admin.post(f"/admin/transacciones/{first}/rechazar")  # sin motivo: no cambia
    assert one(app, Transaction, id=first).status == "en_revision"
    admin.post(f"/admin/transacciones/{first}/rechazar", {"review_note": "Monto incompleto"})
    assert one(app, Reservation, id=reservation_id).status == "pendiente"
    assert pay(customer, reservation_id) != first


@pytest.mark.parametrize("content,name", [
    (b"<script>alert(1)</script>", "captura.png"),
    (b"GIF89a\x01\x00\x01\x00\x00\x00\x00;", "captura.jpg")])
def test_only_real_images_are_accepted(app, customer, content, name):
    transaction_id = pay(customer, book(app, customer))
    response = send_proof(customer, transaction_id, io.BytesIO(content), name)
    assert response.status_code == 200
    assert one(app, Transaction, id=transaction_id).status == "pendiente"
    assert not list((app.config["INSTANCE_DIR"] / "uploads").iterdir())


def test_cannot_approve_without_proof(app, admin, customer):
    transaction_id = pay(customer, book(app, customer))
    admin.post(f"/admin/transacciones/{transaction_id}", {
        "amount": "117.00", "status": "aprobada"})
    assert one(app, Transaction, id=transaction_id).status == "pendiente"


def test_admin_transaction_crud(app, admin, customer):
    reservation_id = book(app, customer)
    response = admin.post("/admin/transacciones/nueva",
                          {"reservation_id": str(reservation_id), "reference": "CAJA-1"})
    assert response.status_code == 302
    transaction_id = int(response.location.rsplit("/", 1)[1])
    admin.post(f"/admin/transacciones/{transaction_id}", {
        "amount": "117.00", "status": "aprobada", "proof": (png(), "p.png")},
        content_type="multipart/form-data")
    assert one(app, Reservation, id=reservation_id).status == "pagada"
    admin.post(f"/admin/transacciones/{transaction_id}/eliminar")
    assert total(app, Transaction) == 0
    assert one(app, Reservation, id=reservation_id).status == "pendiente"


def test_mail_failure_does_not_stop_payment(app, customer):
    app.config.update(SMTP_HOST="127.0.0.1", SMTP_PORT=1)
    transaction_id = pay(customer, book(app, customer))
    assert one(app, Transaction, id=transaction_id)
    assert one(app, Notification, transaction_id=transaction_id).status == "fallido"
