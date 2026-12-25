"""The workspace's database: one SQLite file in data/, opened the same way by everything that reads or writes it.

Each module that keeps rows declares its tables with `table()`, and `connect` makes any that are missing, so a new
module's table needs no migration step and an old database gains it the next time it's opened. A table is only ever
added to: a column a later version needs is added with `column()`, never by changing a CREATE statement.
"""
import sqlite3
from datetime import UTC, datetime

from .workspace import Workspace

# Seconds a connection waits on another's write before it says the database is busy.
BUSY_SECONDS = 30
_TABLES: dict[str, str] = {}
_COLUMNS: list[tuple[str, str, str]] = []


def table(name: str, create: str) -> None:
    """Declare a table, by its CREATE TABLE IF NOT EXISTS statement."""
    if not create.lstrip().upper().startswith("CREATE TABLE IF NOT EXISTS"):
        raise ValueError("A table is declared with CREATE TABLE IF NOT EXISTS, so opening a database never fails on it.")
    _TABLES[name] = create


def column(table_name: str, name: str, declaration: str) -> None:
    """Declare a column added to a table after it was first made."""
    _COLUMNS.append((table_name, name, declaration))


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def connect(found: Workspace) -> sqlite3.Connection:
    """The workspace's database, made if it isn't there, with every declared table and column."""
    found.data.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(found.database_path, timeout=BUSY_SECONDS)
    try:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA journal_mode = WAL")
        for create in _TABLES.values():
            conn.execute(create)
        for table_name, name, declaration in _COLUMNS:
            have = {row["name"] for row in conn.execute(f"PRAGMA table_info({table_name})")}
            if name not in have:
                conn.execute(f"ALTER TABLE {table_name} ADD COLUMN {name} {declaration}")
        conn.commit()
    except BaseException:
        conn.close()
        raise
    return conn
