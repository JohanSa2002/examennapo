"""Comandos: ``flask --app run seed`` y ``flask --app run replicar``."""
from datetime import date, time, timedelta

import click
from sqlalchemy import select

from .models import (Client, ItineraryItem, Promotion, Provider, Service, User, db)


def ensure_admin():
    """Crea el administrador la primera vez. No sobrescribe contraseñas cambiadas."""
    from flask import current_app
    if db.session.scalar(select(User).where(User.role == "admin")):
        return
    admin = User(username=current_app.config["ADMIN_USERNAME"], role="admin")
    admin.set_password(current_app.config["ADMIN_PASSWORD"])
    db.session.add(admin)
    db.session.commit()


def _activity(day, start, end, title, description=None):
    return ItineraryItem(day_number=day, start_time=time(*start), end_time=time(*end),
                         title=title, description=description)


def seed_demo() -> bool:
    """Datos de demostración (ficticios). Solo si no hay giras registradas."""
    if db.session.scalar(select(Service)):
        return False
    transport = Provider(
        name="Transportes del Barú", category="transporte", contact_name="Ana Pittí",
        phone="6111-0001", email="ventas@transbaru.test", address="David, Chiriquí",
        notes="Busitos y 4x4 para giras de montaña.")
    boats = Provider(
        name="Lanchas Boca Chica", category="logistica", contact_name="Luis Caballero",
        phone="6111-0002", email="reservas@lanchas.test", address="Boca Chica, Chiriquí",
        notes="Lanchas, chalecos y capitanes certificados.")
    food = Provider(
        name="Cafetaleros de Boquete", category="alimentacion", contact_name="Marta Serracín",
        phone="6111-0003", email="hola@cafetaleros.test", address="Boquete, Chiriquí",
        notes="Meriendas, almuerzos y catación de café.")

    gulf = Service(
        name="Gira al Golfo de Chiriquí", location="Boca Chica", price=65, capacity=14,
        duration_days=1, duration_hours=9, image="tour-golfo-chiriqui.jpg", provider=boats,
        description="Recorrido en lancha entre islas, snorkel en aguas turquesa y almuerzo "
                    "frente a la playa.")
    gulf.itinerary = [
        _activity(1, (7, 0), (8, 30), "Traslado David – Boca Chica"),
        _activity(1, (8, 30), (11, 30), "Recorrido por las islas y snorkel"),
        _activity(1, (12, 0), (13, 30), "Almuerzo en la playa"),
        _activity(1, (13, 30), (16, 0), "Tiempo libre y regreso"),
    ]
    volcano = Service(
        name="Parque Nacional Volcán Barú", location="Boquete", price=85, capacity=10,
        duration_days=2, duration_hours=8, image="tour-volcan-hike.jpg", provider=transport,
        description="Caminata por el bosque nuboso con ascenso a la cumbre del punto más alto "
                    "de Panamá.")
    volcano.itinerary = [
        _activity(1, (9, 0), (12, 0), "Charla de seguridad y sendero de aclimatación"),
        _activity(1, (14, 0), (17, 0), "Descanso en el campamento base"),
        _activity(2, (4, 0), (8, 0), "Ascenso a la cumbre para ver el amanecer"),
        _activity(2, (8, 30), (12, 0), "Descenso y regreso a Boquete"),
    ]
    coffee = Service(
        name="Ruta del Café en Boquete", location="Boquete", price=40, capacity=16,
        duration_days=1, duration_hours=5, image="tour-boquete-coffee.jpg", provider=food,
        description="Visita una finca cafetalera, cosecha tus granos y cata café de altura.")
    coffee.itinerary = [
        _activity(1, (9, 0), (10, 30), "Recorrido por el cafetal"),
        _activity(1, (10, 30), (12, 0), "Beneficiado y tostado"),
        _activity(1, (12, 0), (14, 0), "Catación y almuerzo típico"),
    ]
    today = date.today()
    promotions = [
        Promotion(title="Temporada de verano", kind="descuento", discount_percent=10,
                  start_date=today, end_date=today + timedelta(days=90),
                  description="10% de descuento en todas las giras."),
        Promotion(title="Festival del Café", kind="evento", discount_percent=15,
                  service=coffee, start_date=today, end_date=today + timedelta(days=60),
                  description="Catación especial con productores locales."),
    ]
    sample = Client(first_name="Cliente", last_name="de Prueba", id_number="DEMO-001",
                    email="cliente@chiriqui.test", phone="6000-1111", client_type="frecuente")
    # Las giras primero (arrastran a sus proveedores) para que los códigos sigan ese orden.
    db.session.add_all([gulf, volcano, coffee, sample, *promotions])
    db.session.commit()
    return True


def init_app(app):
    @app.cli.command("seed")
    def seed_command():
        """Carga giras, proveedores y promociones de ejemplo."""
        click.echo("Datos de ejemplo cargados." if seed_demo()
                   else "Ya hay datos; no se cambió nada.")

    @app.cli.command("replicar")
    @click.option("--todo", is_flag=True, help="Vuelve a copiar todos los registros.")
    def replicate_command(todo):
        """Sincroniza las réplicas ahora."""
        manager = app.extensions["replication"]
        if not manager.targets:
            click.echo("No hay réplicas configuradas (SUPABASE_DB_URL / MONGO_URI).")
            return
        results = manager.full_resync() if todo else manager.sync_once()
        click.echo(f"Registros copiados: {results}")
        for replica in manager.status()["replicas"]:
            if replica["error"]:
                click.echo(f"{replica['name']}: {replica['error']}", err=True)
