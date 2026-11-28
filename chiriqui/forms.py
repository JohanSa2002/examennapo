"""Definición, validación y conversión de campos de formulario."""
import re
from dataclasses import dataclass
from datetime import date, time
from decimal import Decimal, InvalidOperation

EMAIL = re.compile(r"^[^@\s<>,;]+@[^@\s<>,;]+\.[^@\s<>,;]+$")
USERNAME = re.compile(r"^[A-Za-z0-9_.-]{3,60}$")
MIN_PASSWORD = 8


@dataclass
class Field:
    name: str
    label: str
    type: str = "text"   # text email tel textarea int money date time select checkbox password
    required: bool = False
    choices: object = None   # dict {valor: etiqueta} o función que lo devuelve
    min: object = None
    max: object = None
    maxlength: int = None
    help: str = None
    default: object = None
    wide: bool = False

    def options(self) -> dict:
        return self.choices() if callable(self.choices) else (self.choices or {})

    def parse(self, form):
        if self.type == "checkbox":
            return self.name in form
        raw = (form.get(self.name) or "")
        if self.type != "password":
            raw = raw.strip()
        if not raw:
            if self.required:
                raise ValueError("Este campo es obligatorio.")
            return None
        limit = self.maxlength or (2000 if self.type == "textarea" else 255)
        if len(raw) > limit:
            raise ValueError(f"Máximo {limit} caracteres.")
        if self.type == "int":
            if not re.fullmatch(r"-?\d{1,9}", raw):
                raise ValueError("Escriba un número entero.")
            return self._bounded(int(raw))
        if self.type == "money":
            try:
                value = Decimal(raw)
            except InvalidOperation:
                raise ValueError("Escriba un monto válido.") from None
            if not value.is_finite() or not 0 <= value <= Decimal("999999.99"):
                raise ValueError("El monto debe estar entre 0 y 999999.99.")
            return value.quantize(Decimal("0.01"))
        if self.type == "date":
            try:
                value = date.fromisoformat(raw)
            except ValueError:
                raise ValueError("Fecha no válida.") from None
            if not 2000 <= value.year <= 2100:
                raise ValueError("Fecha fuera de rango.")
            return value
        if self.type == "time":
            try:
                return time.fromisoformat(raw)
            except ValueError:
                raise ValueError("Hora no válida.") from None
        if self.type == "email" and not EMAIL.match(raw):
            raise ValueError("Correo no válido.")
        if self.type == "password" and len(raw) < MIN_PASSWORD:
            raise ValueError(f"Use al menos {MIN_PASSWORD} caracteres.")
        if self.type == "select":
            for key in self.options():
                if str(key) == raw:
                    return key
            raise ValueError("Seleccione una opción de la lista.")
        if self.type != "textarea" and any(ord(c) < 32 for c in raw):
            raise ValueError("Contiene caracteres no permitidos.")
        return raw

    def _bounded(self, value):
        if self.min is not None and value < self.min:
            raise ValueError(f"El mínimo es {self.min}.")
        if self.max is not None and value > self.max:
            raise ValueError(f"El máximo es {self.max}.")
        return value


def parse_form(fields, form):
    values, errors = {}, {}
    for field in fields:
        try:
            values[field.name] = field.parse(form)
        except ValueError as error:
            errors[field.name] = str(error)
    return values, errors


def form_values(fields, obj=None, submitted=None) -> dict:
    """Valores a mostrar: lo enviado, el objeto existente o los predeterminados."""
    result = {}
    for field in fields:
        if submitted is not None:
            if field.type == "checkbox":
                value = field.name in submitted
            elif field.type == "password":
                value = ""
            else:
                value = submitted.get(field.name, "")
        elif obj is not None:
            value = getattr(obj, field.name, None)
        else:
            value = field.default() if callable(field.default) else field.default
        if isinstance(value, time):
            value = value.strftime("%H:%M")
        result[field.name] = "" if value is None else value
    return result


def client_fields(include_type=True):
    from .models import CLIENT_TYPES
    fields = [
        Field("first_name", "Nombre", required=True, maxlength=80),
        Field("last_name", "Apellido", required=True, maxlength=80),
        Field("id_number", "Cédula o pasaporte", required=True, maxlength=30),
        Field("email", "Correo electrónico", "email", required=True, maxlength=120),
        Field("phone", "Teléfono", "tel", maxlength=30),
        Field("address", "Dirección", maxlength=200),
    ]
    if include_type:
        fields += [
            Field("client_type", "Tipo de cliente", "select", required=True,
                  choices=CLIENT_TYPES, default="nuevo"),
            Field("notes", "Notas internas", "textarea", wide=True),
        ]
    return fields


ACTIVITY_FIELDS = [
    Field("day_number", "Día", "int", required=True, min=1, default=1),
    Field("start_time", "Inicio", "time", required=True),
    Field("end_time", "Fin", "time", required=True),
    Field("title", "Actividad", required=True, maxlength=120),
    Field("description", "Detalle", maxlength=300, wide=True),
]
