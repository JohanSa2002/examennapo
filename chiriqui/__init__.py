"""Chiriquí, S.A. — aplicación web de turismo (Flask)."""
from flask import Flask, render_template
from sqlalchemy import event

from .config import BASE_DIR, load_config
from .models import db


def create_app(overrides=None) -> Flask:
    config = load_config(overrides)
    app = Flask(
        __name__,
        static_folder=str(BASE_DIR / "static"),
        template_folder=str(BASE_DIR / "templates"),
        instance_path=str(config["INSTANCE_DIR"].resolve()),
    )
    app.config.update(config)
    for folder in ("uploads", "transactions", "mail"):
        (config["INSTANCE_DIR"] / folder).mkdir(parents=True, exist_ok=True)

    db.init_app(app)

    from . import cli, security, views_common
    from .routes import admin, auth, client, public
    from .services import replication

    security.init_app(app)
    views_common.init_app(app)
    for blueprint in (public.bp, auth.bp, client.bp, admin.bp):
        app.register_blueprint(blueprint)
    cli.init_app(app)

    with app.app_context():
        if db.engine.dialect.name == "sqlite":
            @event.listens_for(db.engine, "connect")
            def _sqlite_pragmas(connection, _record):
                cursor = connection.cursor()
                cursor.execute("PRAGMA foreign_keys=ON")
                cursor.execute("PRAGMA journal_mode=WAL")
                cursor.execute("PRAGMA busy_timeout=5000")
                cursor.close()

        replication.init_app(app)
        db.create_all()
        cli.ensure_admin()

    for code, message in (
        (400, "La solicitud no es válida o el formulario expiró."),
        (403, "No tiene permiso para ver esta página."),
        (404, "No encontramos lo que buscaba."),
        (413, "El archivo es demasiado grande (máximo 5 MB)."),
        (429, "Demasiados intentos. Espere unos minutos."),
    ):
        app.register_error_handler(
            code,
            lambda error, code=code, message=message: (
                render_template("errors/error.html", code=code, message=message), code),
        )
    return app
