"""Filtros y variables disponibles en todas las plantillas."""
from datetime import date

from .models import (CLIENT_TYPES, PROMOTION_KINDS, PROVIDER_CATEGORIES, RESERVATION_STATUS,
                     TRANSACTION_STATUS)

STATUS_TONE = {
    "pendiente": "warning", "en_revision": "info", "pagada": "success", "aprobada": "success",
    "cancelada": "muted", "rechazada": "danger", "enviado": "success", "simulado": "info",
    "fallido": "danger",
}


def init_app(app):
    app.jinja_env.filters["money"] = lambda value: f"B/. {value:,.2f}"
    app.jinja_env.filters["fecha"] = lambda value: value.strftime("%d/%m/%Y") if value else "—"
    app.jinja_env.filters["fecha_hora"] = (
        lambda value: value.strftime("%d/%m/%Y %H:%M UTC") if value else "—")
    app.jinja_env.globals.update(
        CLIENT_TYPES=CLIENT_TYPES, PROMOTION_KINDS=PROMOTION_KINDS,
        PROVIDER_CATEGORIES=PROVIDER_CATEGORIES, RESERVATION_STATUS=RESERVATION_STATUS,
        TRANSACTION_STATUS=TRANSACTION_STATUS, STATUS_TONE=STATUS_TONE)

    @app.context_processor
    def common():
        return {"today": date.today()}
