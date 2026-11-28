from sqlalchemy import select

from chiriqui.models import REPLICATED_MODELS, Client, Provider, db

from .conftest import booking_data


def replicas(app):
    manager = app.extensions["replication"]
    return manager, manager.targets["postgres"], manager.targets["mongo"]


def assert_in_sync(app):
    manager, sql, mongo = replicas(app)
    with app.app_context():
        origin = {m.__tablename__: set(db.session.scalars(select(m.id)))
                  for m in REPLICATED_MODELS}
    for table, ids in origin.items():
        assert sql.ids(table) == ids, f"relacional: {table}"
        assert mongo.ids(table) == ids, f"mongo: {table}"


def test_initial_data_reaches_both_replicas(app):
    manager, _, mongo = replicas(app)
    manager.sync_once()
    assert_in_sync(app)
    document = mongo.db["services"].find_one({"_id": 1})
    assert document["name"] == "Gira al Golfo de Chiriquí"
    assert str(document["price"]) == "65.00"


def test_insert_update_delete_are_replicated(app, admin):
    manager, sql, mongo = replicas(app)
    manager.sync_once()
    admin.post("/admin/proveedores/nuevo", {"name": "Réplica", "category": "insumos"})
    with app.app_context():
        provider_id = db.session.scalar(select(Provider.id).filter_by(name="Réplica"))
    manager.sync_once()
    assert mongo.db["providers"].find_one({"_id": provider_id})["name"] == "Réplica"

    admin.post(f"/admin/proveedores/{provider_id}",
               {"name": "Réplica 2", "category": "insumos"})
    manager.sync_once()
    assert mongo.db["providers"].find_one({"_id": provider_id})["name"] == "Réplica 2"

    admin.post(f"/admin/proveedores/{provider_id}/eliminar")
    manager.sync_once()
    assert provider_id not in sql.ids("providers")
    assert provider_id not in mongo.ids("providers")
    assert_in_sync(app)


def test_cascades_are_replicated(app, admin, customer):
    manager = replicas(app)[0]
    customer.post("/mi/reservar/1", booking_data())
    customer.post("/mi/reservas/1/pagar")
    manager.sync_once()
    assert_in_sync(app)
    admin.post("/admin/reservas/1/eliminar")
    admin.post("/admin/servicios/3/eliminar")
    admin.post("/admin/proveedores/1/eliminar")
    manager.sync_once()
    assert_in_sync(app)


def test_passwords_never_leave_the_origin(app):
    manager, sql, mongo = replicas(app)
    manager.sync_once()
    assert "password_hash" not in sql._table("users").columns
    assert all("password_hash" not in doc for doc in mongo.db["users"].find())


def test_a_failed_replica_catches_up_without_blocking_the_other(app, admin, monkeypatch):
    manager, _, mongo = replicas(app)
    manager.sync_once()

    def down(*_args):
        raise ConnectionError("mongodb://usuario:secreto@servidor no responde")

    with monkeypatch.context() as patch:
        patch.setattr(mongo, "apply", down)
        admin.post("/admin/proveedores/nuevo", {"name": "Durante", "category": "insumos"})
        manager.sync_once()
        with app.app_context():
            status = {r["name"]: r for r in manager.status()["replicas"]}
        assert status["postgres"]["pending"] == 0
        assert status["mongo"]["pending"] > 0
        assert "secreto" not in status["mongo"]["error"]

    manager.sync_once()
    assert_in_sync(app)


def test_full_resync_repairs_a_replica(app):
    manager, sql, mongo = replicas(app)
    manager.sync_once()
    mongo.db["clients"].delete_many({})
    mongo.db["providers"].insert_one({"_id": 999, "name": "Sobrante"})
    sql.apply("services", 1, None)
    manager.full_resync()
    assert_in_sync(app)


def test_an_emptied_replica_is_refilled_automatically(app):
    manager, sql, mongo = replicas(app)
    manager.sync_once()
    with sql.engine.begin() as connection:
        sql.metadata.drop_all(connection)
    mongo.db.client.drop_database(mongo.db.name)
    manager.sync_once()  # la relacional avisa del error y prepara las tablas de nuevo
    manager.sync_once()
    assert_in_sync(app)


def test_a_replica_with_old_or_foreign_data_is_recopied(app):
    manager, sql, mongo = replicas(app)
    manager.sync_once()
    for target in (sql, mongo):
        target.save_checkpoint("999@otro-origen")
        target.apply("services", 1, None)
    mongo.db["providers"].insert_one({"_id": 999, "name": "Sobrante"})
    manager.sync_once()
    assert_in_sync(app)


def test_rolled_back_changes_are_not_logged(app):
    manager = replicas(app)[0]
    manager.sync_once()
    with app.app_context():
        db.session.add(Client(first_name="A", last_name="B", id_number="TEMP",
                              email="t@t.test"))
        db.session.flush()
        db.session.rollback()
    assert manager.sync_once() == {"postgres": 0, "mongo": 0}


def test_background_worker_replicates_in_real_time(app, admin):
    import time
    manager, _, mongo = replicas(app)
    app.config.update(REPLICATION_WORKER=True, REPLICATION_INTERVAL=30)
    manager.ensure_worker()
    admin.post("/admin/proveedores/nuevo", {"name": "Tiempo real", "category": "insumos"})
    deadline = time.monotonic() + 10
    while not mongo.db["providers"].find_one({"name": "Tiempo real"}):
        assert time.monotonic() < deadline, "el hilo no replicó el cambio"
        time.sleep(0.05)
