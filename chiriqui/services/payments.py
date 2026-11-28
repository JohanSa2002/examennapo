"""Pagos con Yappy: estados, comprobante, archivo JSON automático y avisos por correo.

El cobro es *simulado*: el cliente paga desde su app Yappy, sube la captura
(JPG/PNG) y un administrador la valida. No se llama a ninguna API de Yappy.
"""
import json
import logging
import secrets
import smtplib
from email.message import EmailMessage
from pathlib import Path

from flask import current_app
from PIL import Image, UnidentifiedImageError

from ..models import (RESERVATION_STATUS, TRANSACTION_STATUS, Notification, Transaction, db,
                      now)
from .booking import BookingError, new_code

log = logging.getLogger(__name__)
MAX_PIXELS = 40_000_000


def _folder(name) -> Path:
    return Path(current_app.config["INSTANCE_DIR"]) / name


# ---------------------------------------------------------------- comprobante

def save_proof(file_storage) -> str:
    """Valida que sea una imagen JPG/PNG real y la vuelve a guardar sin metadatos."""
    if not file_storage or not file_storage.filename:
        raise BookingError("Adjunte la captura del pago (JPG o PNG).")
    try:
        with Image.open(file_storage.stream, formats=("JPEG", "PNG")) as image:
            if image.width * image.height > MAX_PIXELS:
                raise BookingError("La imagen tiene demasiada resolución.")
            image.load()
            extension = "jpg" if image.format == "JPEG" else "png"
            clean = image.convert("RGB")
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError,
            Image.DecompressionBombError) as error:
        if isinstance(error, BookingError):
            raise
        raise BookingError("El archivo no es una imagen JPG o PNG válida.") from error
    name = f"{secrets.token_hex(16)}.{extension}"
    clean.save(_folder("uploads") / name)
    return name


# ---------------------------------------------------------------- estados

def start_payment(reservation, payer_phone=None) -> Transaction:
    if reservation.status == "cancelada":
        raise BookingError("La reserva está cancelada.")
    if reservation.open_transaction:
        return reservation.open_transaction
    transaction = Transaction(
        code=new_code("TX"), reservation=reservation, amount=reservation.total,
        payer_phone=payer_phone, status="pendiente")
    db.session.add(transaction)
    return transaction


def set_status(transaction, status, note=None):
    """Cambia el estado de la transacción y refleja el efecto en la reserva."""
    if status not in TRANSACTION_STATUS:
        raise BookingError("Estado de pago no válido.")
    reservation = transaction.reservation
    if status != "rechazada":
        if reservation.status == "cancelada":
            raise BookingError("La reserva está cancelada.")
        if any(t is not transaction and t.status != "rechazada"
               for t in reservation.transactions):
            raise BookingError("La reserva ya tiene otro pago vigente.")
    if status in ("en_revision", "aprobada") and not transaction.proof_file:
        raise BookingError("Falta la captura del pago.")
    transaction.status = status
    if status in ("aprobada", "rechazada"):
        transaction.reviewed_at = now()
        transaction.review_note = note
    sync_reservation_status(reservation)


def sync_reservation_status(reservation, ignore=None):
    if reservation.status == "cancelada":
        return
    statuses = {t.status for t in reservation.transactions if t is not ignore}
    if "aprobada" in statuses:
        reservation.status = "pagada"
    elif "en_revision" in statuses:
        reservation.status = "en_revision"
    else:
        reservation.status = "pendiente"


def cancel_reservation(reservation):
    reservation.status = "cancelada"
    for transaction in reservation.transactions:
        if transaction.status in ("pendiente", "en_revision"):
            transaction.status = "rechazada"
            transaction.reviewed_at = now()
            transaction.review_note = "Reserva cancelada"


# ---------------------------------------------------------------- JSON automático

def json_path(transaction) -> Path:
    return _folder("transactions") / f"{transaction.code}.json"


def transaction_document(transaction) -> dict:
    reservation = transaction.reservation
    client, service = reservation.client, reservation.service
    return {
        "empresa": "Chiriquí, S.A.",
        "generado_utc": now().isoformat(timespec="seconds") + "Z",
        "transaccion": {
            "codigo": transaction.code,
            "metodo": "Yappy",
            "monto": f"{transaction.amount:.2f}",
            "moneda": "USD",
            "estado": transaction.status,
            "estado_texto": TRANSACTION_STATUS[transaction.status],
            "telefono_pagador": transaction.payer_phone,
            "referencia": transaction.reference,
            "comprobante": transaction.proof_file,
            "revisado_utc": (transaction.reviewed_at.isoformat(timespec="seconds") + "Z"
                             if transaction.reviewed_at else None),
            "nota_revision": transaction.review_note,
        },
        "reserva": {
            "codigo": reservation.code,
            "estado": RESERVATION_STATUS[reservation.status],
            "fecha_inicio": reservation.start_date.isoformat(),
            "fecha_fin": reservation.end_date.isoformat(),
            "duracion_dias": reservation.duration_days,
            "horas_por_dia": reservation.duration_hours,
            "personas": reservation.people,
            "precio_por_persona": f"{reservation.unit_price:.2f}",
            "descuento": f"{reservation.discount:.2f}",
            "promocion": reservation.promotion.title if reservation.promotion else None,
            "total": f"{reservation.total:.2f}",
            "itinerario": [
                {"dia": i.day_number, "inicio": i.start_time.strftime("%H:%M"),
                 "fin": i.end_time.strftime("%H:%M"), "actividad": i.title}
                for i in sorted(reservation.itinerary,
                                key=lambda i: (i.day_number, i.start_time))],
        },
        "cliente": {"nombre": client.full_name, "identificacion": client.id_number,
                    "correo": client.email, "telefono": client.phone},
        "servicio": {"nombre": service.name, "lugar": service.location},
    }


def write_json(transaction) -> Path:
    path = json_path(transaction)
    path.write_text(json.dumps(transaction_document(transaction), ensure_ascii=False,
                               indent=2), encoding="utf-8")
    return path


# ---------------------------------------------------------------- correo

def _deliver(message: EmailMessage):
    """Envía por SMTP; sin servidor configurado guarda un .eml en instance/mail."""
    config = current_app.config
    if not config["SMTP_HOST"]:
        path = _folder("mail") / f"{now():%Y%m%d-%H%M%S}-{secrets.token_hex(4)}.eml"
        path.write_bytes(bytes(message))
        return "simulado", path.name
    server_class = smtplib.SMTP_SSL if config["SMTP_PORT"] == 465 else smtplib.SMTP
    with server_class(config["SMTP_HOST"], config["SMTP_PORT"], timeout=8) as server:
        if server_class is smtplib.SMTP and config["SMTP_TLS"]:
            server.starttls()
        if config["SMTP_USER"]:
            server.login(config["SMTP_USER"], config["SMTP_PASSWORD"])
        server.send_message(message)
    return "enviado", None


def notify(transaction, headline: str):
    """Avisa al cliente y a la empresa. Un fallo de correo no detiene el pago."""
    config = current_app.config
    reservation = transaction.reservation
    client = reservation.client
    subject = f"{headline} · {transaction.code}"
    body = (
        f"{headline}\n\n"
        f"Transacción: {transaction.code} ({TRANSACTION_STATUS[transaction.status]})\n"
        f"Reserva: {reservation.code} ({RESERVATION_STATUS[reservation.status]})\n"
        f"Gira: {reservation.service.name}\n"
        f"Fecha: {reservation.start_date:%d/%m/%Y} · {reservation.duration_days} día(s)\n"
        f"Personas: {reservation.people}\n"
        f"Monto: B/. {transaction.amount:.2f} (Yappy)\n"
        + (f"Nota: {transaction.review_note}\n" if transaction.review_note else "")
        + "\nChiriquí, S.A.\n")
    path = json_path(transaction)
    recipients = ((client.email, f"Hola {client.first_name},\n\n{body}", False),
                  (config["COMPANY_EMAIL"],
                   f"Cliente: {client.full_name} <{client.email}>\n\n{body}", True))
    for address, text, for_company in recipients:
        try:
            message = EmailMessage()
            message["From"] = config["MAIL_FROM"]
            message["To"] = address
            message["Subject"] = subject
            message.set_content(text)
            if path.exists():
                message.add_attachment(path.read_bytes(), maintype="application",
                                       subtype="json", filename=path.name)
            proof = transaction.proof_file and _folder("uploads") / transaction.proof_file
            if for_company and proof and proof.exists():
                message.add_attachment(
                    proof.read_bytes(), maintype="image",
                    subtype="png" if proof.suffix == ".png" else "jpeg", filename=proof.name)
            status, detail = _deliver(message)
        except (OSError, smtplib.SMTPException, ValueError) as error:
            log.warning("No se pudo enviar el correo de %s: %s", transaction.code, error)
            status, detail = "fallido", str(error)[:300]
        db.session.add(Notification(transaction=transaction, recipient=address,
                                    subject=subject, status=status, detail=detail))


def publish(transaction, headline: str):
    """Confirma el cambio, genera el JSON y notifica."""
    db.session.commit()
    write_json(transaction)
    notify(transaction, headline)
    db.session.commit()
