"""Sesión, control de acceso, CSRF, límite de intentos y cabeceras de seguridad."""
import secrets
import threading
import time
from functools import wraps

from flask import abort, flash, g, redirect, request, session, url_for

from .models import User, db

CSP = ("default-src 'self'; img-src 'self' data:; "
       "style-src 'self' https://fonts.googleapis.com; "
       "font-src 'self' https://fonts.gstatic.com; "
       "frame-ancestors 'none'; base-uri 'self'; form-action 'self'; object-src 'none'")

MAX_ATTEMPTS = 5
LOCK_SECONDS = 300


class LoginLimiter:
    """Bloquea temporalmente tras varios intentos fallidos (en memoria)."""

    def __init__(self):
        self._failures = {}
        self._lock = threading.Lock()

    def _recent(self, key):
        limit = time.monotonic() - LOCK_SECONDS
        recent = [t for t in self._failures.get(key, []) if t > limit]
        if recent:
            self._failures[key] = recent
        else:
            self._failures.pop(key, None)
        return recent

    def blocked(self, key) -> bool:
        with self._lock:
            return len(self._recent(key)) >= MAX_ATTEMPTS

    def fail(self, key):
        with self._lock:
            self._failures[key] = self._recent(key) + [time.monotonic()]

    def clear(self, key):
        with self._lock:
            self._failures.pop(key, None)


def csrf_token() -> str:
    if "_csrf" not in session:
        session["_csrf"] = secrets.token_urlsafe(32)
    return session["_csrf"]


def _session_stamp(user) -> str:
    # Cambiar la contraseña invalida las sesiones abiertas.
    return user.password_hash[-16:]


def log_in(user):
    session.clear()
    session.permanent = True
    session["user_id"] = user.id
    session["stamp"] = _session_stamp(user)
    g.user = user


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            flash("Inicie sesión para continuar.", "info")
            return redirect(url_for("auth.login", next=request.full_path.rstrip("?")))
        return view(*args, **kwargs)
    return wrapped


def require_admin():
    if g.user is None:
        flash("Inicie sesión como administrador.", "info")
        return redirect(url_for("auth.login", next=request.full_path.rstrip("?")))
    if not g.user.is_admin:
        abort(403)
    return None


def client_required(view):
    @wraps(view)
    @login_required
    def wrapped(*args, **kwargs):
        if g.user.client is None:
            abort(403)
        return view(*args, **kwargs)
    return wrapped


def safe_next(target):
    """Solo permite redirecciones internas."""
    if target and target.startswith("/") and not target.startswith("//") and "\\" not in target \
            and not any(ord(c) < 32 for c in target):
        return target
    return None


def init_app(app):
    app.extensions["login_limiter"] = LoginLimiter()
    app.jinja_env.globals["csrf_token"] = csrf_token

    @app.before_request
    def load_user():
        g.user = None
        if request.endpoint == "static":
            return
        user_id = session.get("user_id")
        if user_id:
            user = db.session.get(User, user_id)
            if user and session.get("stamp") == _session_stamp(user):
                g.user = user
            else:
                session.clear()

    @app.before_request
    def check_csrf():
        if app.config["CSRF_ENABLED"] and request.method in ("POST", "PUT", "PATCH", "DELETE"):
            sent = request.form.get("_csrf") or request.headers.get("X-CSRF-Token") or ""
            expected = session.get("_csrf") or ""
            if not expected or not secrets.compare_digest(sent.encode(), expected.encode()):
                abort(400)

    @app.after_request
    def headers(response):
        response.headers.setdefault("Content-Security-Policy", CSP)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        response.headers.setdefault("Permissions-Policy", "camera=(), geolocation=()")
        if request.endpoint != "static" and g.get("user") is not None:
            response.headers["Cache-Control"] = "no-store"
        return response
