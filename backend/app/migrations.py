"""Explicit, additive versioned migrations. Never run implicitly at startup.

Usage: python -m app.migrations (with DATABASE_URL set to the intended database).
Legacy rows retain NULL ownership and remain quarantined by application filters.
"""
from sqlalchemy import inspect, text
from app.database import Base, engine
from app.models import document, search  # register tables
from app.models import identity
from app.models import job

VERSION = 2


def upgrade(target_engine):
    with target_engine.begin() as connection:
        connection.execute(text("CREATE TABLE IF NOT EXISTS rag_schema_version (version INTEGER PRIMARY KEY)"))
        version = connection.execute(text("SELECT MAX(version) FROM rag_schema_version")).scalar() or 0
        if version > VERSION:
            raise RuntimeError("Database schema is newer than this application")
        if version == VERSION:
            return
        Base.metadata.create_all(connection)
        for table in ("documents", "search_events"):
            columns = {c["name"] for c in inspect(connection).get_columns(table)}
            for column, reference in (("workspace_id", "workspaces"), ("owner_id", "users")):
                if column not in columns:
                    connection.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} INTEGER REFERENCES {reference}(id)"))
                connection.execute(text(f"CREATE INDEX IF NOT EXISTS ix_{table}_{column} ON {table} ({column})"))
        if version < 1:
            connection.execute(text("INSERT INTO rag_schema_version (version) VALUES (1)"))
        if version < 2:
            # SQLite Enum is stored as VARCHAR without a CHECK constraint in this schema.
            # Existing rows and ownership are left untouched.
            connection.execute(text("INSERT INTO rag_schema_version (version) VALUES (2)"))


def require_current_schema(target_engine):
    try:
        with target_engine.connect() as connection:
            version = connection.execute(text("SELECT MAX(version) FROM rag_schema_version")).scalar()
        if version != VERSION:
            raise ValueError("Version mismatch")
    except Exception:
        raise RuntimeError("Database migration required; back up data and run python -m app.migrations offline") from None


if __name__ == "__main__":
    upgrade(engine)
    print("Schema migration complete. Existing shared rows remain unassigned.")
