"""Ingreso protegido, registro de clientes y cambio de contraseña."""
from flask import (Blueprint, current_app, flash, g, redirect, render_template, request,
                   session, url_for)
from sqlalchemy import func, select
from werkzeug.security import check_password_hash, generate_password_hash

from ..forms import USERNAME, Field, client_fields, form_values, parse_form
from ..models import Client, User, db
from ..security import log_in, login_required, safe_next

bp = Blueprint("auth", __name__)
# Se verifica aunque el usuario no exista, para no revelarlo por el tiempo de respuesta.
_DUMMY_HASH = generate_password_hash("usuario-inexistente")

ACCOUNT_FIELDS = [
    Field("username", "Usuario", required=True, maxlength=60,
          help="3 a 60 caracteres: letras, números, punto, guion."),
    Field("password", "Contraseña", "password", required=True, maxlength=128,
          help="Mínimo 8 caracteres."),
]


def home_for(user):
    return url_for("admin.dashboard" if user.is_admin else "client.dashboard")


def find_user(username):
    return db.session.scalar(
        select(User).where(func.lower(User.username) == username.lower()))


@bp.route("/ingresar", methods=["GET", "POST"])
def login():
    if g.user:
        return redirect(home_for(g.user))
    username = ""
    if request.method == "POST":
        username = request.form.get("username", "").strip()[:60]
        password = request.form.get("password", "")[:128]
        limiter = current_app.extensions["login_limiter"]
        key = f"{request.remote_addr}|{username.lower()}"
        if limiter.blocked(key):
            flash("Demasiados intentos fallidos. Espere 5 minutos.", "error")
            return render_template("auth/login.html", username=username), 429
        user = find_user(username)
        if user is None:
            check_password_hash(_DUMMY_HASH, password)
        if user and user.check_password(password):
            limiter.clear(key)
            log_in(user)
            flash("Sesión iniciada. ¡Bienvenido!", "success")
            return redirect(safe_next(request.args.get("next")) or home_for(user))
        limiter.fail(key)
        flash("Usuario o contraseña incorrectos.", "error")
    return render_template("auth/login.html", username=username)


@bp.route("/registro", methods=["GET", "POST"])
def register():
    if g.user:
        return redirect(home_for(g.user))
    fields = client_fields(include_type=False) + ACCOUNT_FIELDS
    errors = {}
    if request.method == "POST":
        values, errors = parse_form(fields, request.form)
        username = values.get("username")
        if username and not USERNAME.match(username):
            errors["username"] = "Use letras, números, punto o guion (mínimo 3)."
        elif username and find_user(username):
            errors["username"] = "Ese usuario ya existe."
        if values.get("id_number") and db.session.scalar(
                select(Client).where(Client.id_number == values["id_number"])):
            errors["id_number"] = ("Ya existe un cliente con esta identificación. "
                                   "Pida a la empresa que active su acceso.")
        if not errors:
            password = values.pop("password")
            values.pop("username")
            client = Client(client_type="nuevo", **values)
            user = User(username=username, role="client", client=client)
            user.set_password(password)
            db.session.add_all([client, user])
            db.session.commit()
            log_in(user)
            flash("Cuenta creada. Ya puede reservar su gira.", "success")
            return redirect(safe_next(request.args.get("next")) or home_for(user))
    submitted = request.form if request.method == "POST" else None
    return render_template("auth/register.html", fields=fields, errors=errors,
                           values=form_values(fields, submitted=submitted))


@bp.post("/salir")
def logout():
    session.clear()
    flash("Sesión cerrada.", "success")
    return redirect(url_for("public.home"))


@bp.route("/cuenta", methods=["GET", "POST"])
@login_required
def account():
    """Datos de contacto del cliente y cambio de contraseña."""
    client = g.user.client
    profile = [f for f in client_fields(include_type=False) if f.name != "id_number"] \
        if client else []
    password_fields = [
        Field("current_password", "Contraseña actual", "password", required=True),
        Field("new_password", "Contraseña nueva", "password", required=True, maxlength=128),
    ]
    section = request.form.get("section")
    errors = {}
    if request.method == "POST" and section == "profile" and client:
        values, errors = parse_form(profile, request.form)
        if not errors:
            for name, value in values.items():
                setattr(client, name, value)
            db.session.commit()
            flash("Datos actualizados.", "success")
            return redirect(url_for("auth.account"))
    elif request.method == "POST" and section == "password":
        values, errors = parse_form(password_fields, request.form)
        if not errors and not g.user.check_password(values["current_password"]):
            errors["current_password"] = "No coincide con su contraseña."
        if not errors:
            g.user.set_password(values["new_password"])
            db.session.commit()
            log_in(g.user)
            flash("Contraseña actualizada.", "success")
            return redirect(url_for("auth.account"))
    submitted = request.form if request.method == "POST" and section == "profile" else None
    return render_template(
        "auth/account.html", profile=profile, password_fields=password_fields, errors=errors,
        profile_values=form_values(profile, client, submitted))
