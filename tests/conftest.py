import io
import re
from datetime import date, timedelta

import mongomock
import pytest
from PIL import Image

from chiriqui import create_app
from chiriqui.cli import seed_demo
from chiriqui.services.replication import MongoReplica, SqlReplica

BLANK = {"REPLICA_SQL_URL": "", "MONGO_URI": "", "SMTP_HOST": "", "REPLICATION_WORKER": False,
         "ADMIN_USERNAME": "admin", "ADMIN_PASSWORD": "admin2026",
         "COMPANY_EMAIL": "empresa@chiriqui.test", "SECRET_KEY": "solo-pruebas"}


@pytest.fixture
def app(tmp_path):
    application = create_app({
        **BLANK, "TESTING": True, "INSTANCE_DIR": tmp_path,
        "SQLALCHEMY_DATABASE_URI": f"sqlite:///{(tmp_path / 'origen.db').as_posix()}"})
    # Réplicas de prueba: una relacional (SQLite) y una MongoDB en memoria.
    manager = application.extensions["replication"]
    manager.targets["postgres"] = SqlReplica(
        f"sqlite:///{(tmp_path / 'replica.db').as_posix()}")
    manager.targets["mongo"] = MongoReplica("", "chiriqui", client=mongomock.MongoClient())
    with application.app_context():
        seed_demo()
    yield application


class Browser:
    """Cliente de pruebas que envía el token CSRF como lo haría un navegador."""

    def __init__(self, app):
        self.http = app.test_client()

    def token(self):
        page = self.http.get("/promociones").get_data(as_text=True)
        found = re.search(r'name="_csrf" value="([^"]+)"', page)
        if not found:
            page = self.http.get("/ingresar").get_data(as_text=True)
            found = re.search(r'name="_csrf" value="([^"]+)"', page)
        return found.group(1)

    def get(self, url, **kwargs):
        return self.http.get(url, **kwargs)

    def post(self, url, data=None, **kwargs):
        return self.http.post(url, data={"_csrf": self.token(), **(data or {})}, **kwargs)

    def login(self, username, password):
        return self.post("/ingresar", {"username": username, "password": password})


@pytest.fixture
def anonymous(app):
    return Browser(app)


@pytest.fixture
def admin(app):
    browser = Browser(app)
    assert browser.login("admin", "admin2026").status_code == 302
    return browser


def register(app, username="viajera", id_number="8-000-001"):
    browser = Browser(app)
    response = browser.post("/registro", {
        "first_name": "Persona", "last_name": "Prueba", "id_number": id_number,
        "email": f"{username}@correo.test", "phone": "6000-2222", "username": username,
        "password": "clave-segura-1"})
    assert response.status_code == 302, response.get_data(as_text=True)
    return browser


@pytest.fixture
def customer(app):
    return register(app)


def tour_date(days=14):
    return (date.today() + timedelta(days=days)).isoformat()


def booking_data(**changes):
    data = {"start_date": tour_date(), "people": "2", "duration_days": "1",
            "duration_hours": "9", "notes": ""}
    data.update(changes)
    return data


def png(color=(15, 118, 110)):
    buffer = io.BytesIO()
    Image.new("RGB", (60, 90), color).save(buffer, "PNG")
    buffer.seek(0)
    return buffer
