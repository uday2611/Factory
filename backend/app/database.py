"""SQLite connection, schema initialization, and lifecycle management."""

from contextlib import nullcontext
from pathlib import Path
from threading import Lock

from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import DeclarativeBase, sessionmaker
from sqlalchemy.pool import StaticPool


class Base(DeclarativeBase):
    pass


class Database:
    def __init__(self, database_url: str) -> None:
        url = make_url(database_url)
        self.is_memory = url.database == ":memory:"
        self.import_lock = Lock()
        if url.database and url.database != ":memory:":
            Path(url.database).parent.mkdir(parents=True, exist_ok=True)

        engine_options = {"connect_args": {"check_same_thread": False}, "hide_parameters": True}
        if self.is_memory:
            self.engine = create_engine(url, poolclass=StaticPool, **engine_options)
        else:
            self.engine = create_engine(url, **engine_options)

        @event.listens_for(self.engine, "connect")
        def configure_sqlite(connection, _connection_record) -> None:
            cursor = connection.cursor()
            try:
                cursor.execute("PRAGMA foreign_keys=ON")
                cursor.execute("PRAGMA busy_timeout=30000")
            finally:
                cursor.close()

        self.session_factory = sessionmaker(bind=self.engine, expire_on_commit=False)

    def initialize(self) -> None:
        from app.migrations import initialize_schema

        initialize_schema(self.engine)

    def read_lock(self):
        # The in-memory test database uses a single shared SQLite connection.
        return self.import_lock if self.is_memory else nullcontext()

    def check_connection(self) -> None:
        with self.read_lock(), self.engine.connect() as connection:
            connection.execute(text("SELECT 1")).scalar_one()

    def close(self) -> None:
        self.engine.dispose()
