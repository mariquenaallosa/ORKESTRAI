from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine, event

ALEMBIC_DIR = Path(__file__).resolve().parents[1] / "alembic"

_engines: dict[Path, Engine] = {}


def create_database_engine(path: Path) -> Engine:
    path.parent.mkdir(parents=True, exist_ok=True)
    # The server reads in the event loop while provider calls run in threads.
    engine = create_engine(
        f"sqlite:///{path}", connect_args={"check_same_thread": False}
    )

    @event.listens_for(engine, "connect")
    def configure_connection(dbapi_connection, _record) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        # WAL lets event streams read while a background run writes.
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.close()

    return engine


def migrate(engine: Engine) -> None:
    """Apply every pending Alembic migration to the database."""
    config = Config()
    config.set_main_option("script_location", str(ALEMBIC_DIR))
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "head")


def get_engine(path: Path) -> Engine:
    """Return the engine for a database file, migrating it on first use."""
    engine = _engines.get(path)
    if engine is None:
        engine = create_database_engine(path)
        migrate(engine)
        _engines[path] = engine
    return engine


def dispose_engines() -> None:
    """Close every cached engine, as a process restart would."""
    for engine in _engines.values():
        engine.dispose()
    _engines.clear()
