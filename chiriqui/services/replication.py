"""Replicación en tiempo real: origen -> PostgreSQL/Supabase (relacional) y MongoDB (NoSQL).

Cómo funciona (patrón *outbox*):

1. Cada INSERT/UPDATE/DELETE del ORM agrega una fila a ``replication_log`` dentro de la
   misma transacción, así que ningún cambio confirmado se pierde.
2. Un hilo en segundo plano despierta al confirmar la transacción, lee el estado actual
   del registro en el origen y lo copia (o lo borra) en cada réplica.
3. Cada réplica guarda su propio avance. Si una está caída, las demás siguen y la
   pendiente se pone al día cuando vuelve.
4. Cada réplica guarda además una marca de ese avance. Si no coincide con la del origen
   (base nueva, vaciada o cambiada por otra), se vuelve a copiar todo.
"""
import logging
import re
import threading
from datetime import date, datetime, time
from decimal import Decimal

from flask import current_app, has_app_context
from sqlalchemy import (Column, Integer, MetaData, String, Table, create_engine, delete,
                        event, func, insert, select)
from sqlalchemy.schema import CreateSchema

from ..models import (PRIVATE_COLUMNS, REPLICATED_MODELS, ReplicationLog, ReplicationState,
                      db, now)

log = logging.getLogger(__name__)
BATCH_SIZE = 500
TABLES = {model.__tablename__: model.__table__ for model in REPLICATED_MODELS}
CHECKPOINT = "replication_checkpoint"  # vive en cada réplica


def public_columns(table_name):
    hidden = PRIVATE_COLUMNS.get(table_name, set())
    return [c for c in TABLES[table_name].columns if c.name not in hidden]


# --------------------------------------------------------------------------- captura

def _capture(session, _flush_context):
    changes = []
    groups = (
        ("insert", session.new),
        ("update", [o for o in session.dirty
                    if session.is_modified(o, include_collections=False)]),
        ("delete", session.deleted),
    )
    for operation, objects in groups:
        for obj in objects:
            if isinstance(obj, REPLICATED_MODELS):
                changes.append({"table_name": obj.__tablename__, "record_id": obj.id,
                                "operation": operation, "created_at": now()})
    if changes:
        session.connection().execute(insert(ReplicationLog.__table__), changes)
        session.info["replication_dirty"] = True


def _after_commit(session):
    if session.info.pop("replication_dirty", False) and has_app_context():
        manager = current_app.extensions.get("replication")
        if manager:
            manager.wake()


def _after_rollback(session):
    session.info.pop("replication_dirty", None)


# --------------------------------------------------------------------------- réplicas

class SqlReplica:
    """Réplica relacional. Sin llaves foráneas: es una copia, el origen valida."""

    name = "postgres"
    label = "PostgreSQL / Supabase (relacional)"

    def __init__(self, url: str, schema: str = ""):
        url = re.sub(r"^postgres(ql)?://", "postgresql+psycopg://", url)
        options = {"pool_pre_ping": True}
        if url.startswith("postgresql"):
            # prepare_threshold=None es compatible con el "pooler" de Supabase
            options["connect_args"] = {"connect_timeout": 5, "prepare_threshold": None}
        self.engine = create_engine(url, **options)
        self.schema = schema if self.engine.dialect.name == "postgresql" else None
        self.metadata = MetaData(schema=self.schema or None)
        for name in TABLES:
            Table(name, self.metadata, *[
                Column(c.name, c.type, primary_key=c.primary_key,
                       autoincrement=False, nullable=not c.primary_key)
                for c in public_columns(name)])
        Table(CHECKPOINT, self.metadata,
              Column("id", Integer, primary_key=True, autoincrement=False),
              Column("value", String(80), nullable=False))
        self._ready = False

    def _table(self, name):
        return self.metadata.tables[f"{self.schema}.{name}" if self.schema else name]

    def prepare(self):
        if self._ready:
            return
        with self.engine.begin() as connection:
            if self.schema:
                connection.execute(CreateSchema(self.schema, if_not_exists=True))
            self.metadata.create_all(connection)
        self._ready = True

    def reset(self):
        self._ready = False

    def apply(self, table_name, record_id, row):
        table = self._table(table_name)
        with self.engine.begin() as connection:
            connection.execute(delete(table).where(table.c.id == record_id))
            if row is not None:
                connection.execute(insert(table).values(**row))

    def checkpoint(self):
        table = self._table(CHECKPOINT)
        with self.engine.connect() as connection:
            return connection.scalar(select(table.c.value).where(table.c.id == 1))

    def save_checkpoint(self, value):
        table = self._table(CHECKPOINT)
        with self.engine.begin() as connection:
            connection.execute(delete(table))
            connection.execute(insert(table).values(id=1, value=value))

    def ids(self, table_name):
        table = self._table(table_name)
        with self.engine.connect() as connection:
            return set(connection.scalars(select(table.c.id)))

    def counts(self):
        with self.engine.connect() as connection:
            return {name: connection.scalar(select(func.count()).select_from(self._table(name)))
                    for name in TABLES}


class MongoReplica:
    """Réplica NoSQL: una colección por tabla y ``_id`` igual a la llave primaria."""

    name = "mongo"
    label = "MongoDB (no relacional)"

    def __init__(self, uri: str, database: str, client=None):
        if client is None:
            from pymongo import MongoClient
            client = MongoClient(uri, serverSelectionTimeoutMS=3000)
        self.db = client[database]

    def prepare(self):
        pass

    def reset(self):
        pass

    @staticmethod
    def to_document(row):
        from bson.decimal128 import Decimal128

        def convert(value):
            if isinstance(value, Decimal):
                return Decimal128(value)
            if isinstance(value, time):
                return value.strftime("%H:%M")
            if isinstance(value, date) and not isinstance(value, datetime):
                return datetime(value.year, value.month, value.day)
            return value

        return {("_id" if key == "id" else key): convert(value) for key, value in row.items()}

    def apply(self, table_name, record_id, row):
        collection = self.db[table_name]
        if row is None:
            collection.delete_one({"_id": record_id})
        else:
            collection.replace_one({"_id": record_id}, self.to_document(row), upsert=True)

    def checkpoint(self):
        document = self.db[CHECKPOINT].find_one({"_id": 1})
        return document["value"] if document else None

    def save_checkpoint(self, value):
        self.db[CHECKPOINT].replace_one({"_id": 1}, {"_id": 1, "value": value}, upsert=True)

    def ids(self, table_name):
        return {doc["_id"] for doc in self.db[table_name].find({}, {"_id": 1})}

    def counts(self):
        return {name: self.db[name].count_documents({}) for name in TABLES}


# --------------------------------------------------------------------------- gestor

def _clean_error(error: Exception) -> str:
    text = f"{type(error).__name__}: {error}"
    text = re.sub(r"//[^/@\s]+@", "//***@", text)  # nunca mostrar credenciales
    return text.split("\n(Background")[0][:500]


class ReplicationManager:
    def __init__(self, app):
        self.app = app
        self.targets = {}
        self.setup_errors = {}
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._worker = None
        config = app.config
        self._add("postgres", config.get("REPLICA_SQL_URL"),
                  lambda: SqlReplica(config["REPLICA_SQL_URL"], config["REPLICA_SQL_SCHEMA"]))
        self._add("mongo", config.get("MONGO_URI"),
                  lambda: MongoReplica(config["MONGO_URI"], config["MONGO_DB"]))

    def _add(self, name, configured, factory):
        if not configured:
            return
        try:
            self.targets[name] = factory()
        except Exception as error:  # URL mal escrita, etc.
            self.setup_errors[name] = _clean_error(error)
            log.warning("No se pudo configurar la réplica %s: %s", name, self.setup_errors[name])

    # -- sincronización -------------------------------------------------------
    @staticmethod
    def _read(table_name, record_id):
        statement = select(*public_columns(table_name)).where(
            TABLES[table_name].c.id == record_id)
        row = db.session.execute(statement).mappings().first()
        return dict(row) if row else None

    @staticmethod
    def _state(name):
        state = db.session.get(ReplicationState, name)
        if state is None:
            state = ReplicationState(target=name, last_log_id=0)
            db.session.add(state)
            db.session.commit()
        return state

    @staticmethod
    def _checkpoint(log_id):
        """Marca de avance; la fecha distingue una base de origen de otra."""
        stamp = db.session.scalar(
            select(ReplicationLog.created_at).where(ReplicationLog.id == log_id))
        return f"{log_id}@{stamp.isoformat()}" if stamp else str(log_id)

    def _copy_all(self, target, state) -> int:
        """Iguala la réplica al origen. El avance se guarda solo si termina bien."""
        last_id = db.session.scalar(select(func.max(ReplicationLog.id))) or 0
        total = 0
        for table_name in TABLES:
            rows = db.session.execute(select(*public_columns(table_name))).mappings().all()
            keep = {row["id"] for row in rows}
            for stale in target.ids(table_name) - keep:
                target.apply(table_name, stale, None)
            for row in rows:
                target.apply(table_name, row["id"], dict(row))
                total += 1
        target.save_checkpoint(self._checkpoint(last_id))
        state.last_log_id = last_id
        state.last_success_at = now()
        state.last_error = None
        return total

    def sync_once(self) -> dict:
        """Aplica los cambios pendientes. Devuelve cuántos registros copió cada réplica."""
        applied = {}
        with self._lock, self.app.app_context():
            for name, target in self.targets.items():
                applied[name] = self._sync_target(name, target)
        return applied

    def _sync_target(self, name, target) -> int:
        state = self._state(name)
        total = 0
        try:
            target.prepare()
            if target.checkpoint() != self._checkpoint(state.last_log_id):
                # Réplica nueva, vaciada o de otro origen: no basta con lo pendiente.
                state.last_log_id = 0
                db.session.commit()
                total += self._copy_all(target, state)
                db.session.commit()
            while True:
                entries = db.session.scalars(
                    select(ReplicationLog).where(ReplicationLog.id > state.last_log_id)
                    .order_by(ReplicationLog.id).limit(BATCH_SIZE)).all()
                if not entries:
                    break
                done = set()
                for entry in entries:
                    key = (entry.table_name, entry.record_id)
                    if key not in done and entry.table_name in TABLES:
                        target.apply(*key, self._read(*key))
                        done.add(key)
                        total += 1
                last_id = entries[-1].id
                target.save_checkpoint(self._checkpoint(last_id))
                state.last_log_id = last_id
                state.last_success_at = now()
                state.last_error = None
                db.session.commit()
            if state.last_error:
                state.last_error = None
                db.session.commit()
        except Exception as error:
            db.session.rollback()
            target.reset()
            state = self._state(name)
            state.last_error = _clean_error(error)
            db.session.commit()
            log.warning("Réplica %s: %s", name, state.last_error)
        return total

    def full_resync(self) -> dict:
        """Copia todo desde cero y elimina de las réplicas lo que ya no existe."""
        results = {}
        with self._lock, self.app.app_context():
            for name, target in self.targets.items():
                state = self._state(name)
                try:
                    target.reset()
                    target.prepare()
                    results[name] = self._copy_all(target, state)
                except Exception as error:
                    target.reset()
                    state.last_error = _clean_error(error)
                    results[name] = None
                db.session.commit()
        return results

    # -- estado ---------------------------------------------------------------
    def status(self) -> dict:
        origin = {name: db.session.scalar(select(func.count()).select_from(table))
                  for name, table in TABLES.items()}
        replicas = []
        for name, label in ((SqlReplica.name, SqlReplica.label),
                            (MongoReplica.name, MongoReplica.label)):
            target = self.targets.get(name)
            info = {"name": name, "label": label, "configured": target is not None,
                    "connected": False, "pending": None, "counts": {},
                    "last_success_at": None, "error": self.setup_errors.get(name)}
            if target is not None:
                state = db.session.get(ReplicationState, name)
                last_id = state.last_log_id if state else 0
                info["pending"] = db.session.scalar(
                    select(func.count()).select_from(ReplicationLog)
                    .where(ReplicationLog.id > last_id))
                if state and state.last_success_at:
                    info["last_success_at"] = state.last_success_at.isoformat() + "Z"
                info["error"] = state.last_error if state else None
                # Si la última sincronización falló no insistimos: evita esperas largas.
                if not info["error"]:
                    try:
                        target.prepare()
                        info["counts"] = target.counts()
                        info["connected"] = True
                    except Exception as error:
                        target.reset()
                        info["error"] = _clean_error(error)
            replicas.append(info)
        return {"origin": origin, "replicas": replicas}

    # -- hilo en segundo plano ------------------------------------------------
    def wake(self):
        self._wake.set()

    def ensure_worker(self):
        if not (self.targets and self.app.config["REPLICATION_WORKER"]):
            return
        if self._worker is None or not self._worker.is_alive():
            self._worker = threading.Thread(target=self._run, name="replication", daemon=True)
            self._worker.start()

    def _run(self):
        while True:
            self._wake.clear()
            try:
                self.sync_once()
            except Exception:
                log.exception("Fallo inesperado en la replicación")
            self._wake.wait(self.app.config["REPLICATION_INTERVAL"])


def init_app(app):
    for name, handler in (("after_flush", _capture), ("after_commit", _after_commit),
                          ("after_rollback", _after_rollback)):
        if not event.contains(db.session, name, handler):
            event.listen(db.session, name, handler)
    manager = ReplicationManager(app)
    app.extensions["replication"] = manager
    app.before_request(manager.ensure_worker)
