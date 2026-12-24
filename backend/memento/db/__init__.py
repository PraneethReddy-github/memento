"""SQLite access: one connection per thread, serialised writes, versioned migrations."""

from __future__ import annotations

import re
import sqlite3
import threading
from collections.abc import Iterable, Iterator, Sequence
from contextlib import contextmanager
from importlib import resources
from pathlib import Path
from typing import Any

from ..util import MementoError, now_ms

Row = dict[str, Any]
Params = Sequence[Any] | dict[str, Any]


class SchemaError(MementoError):
    status = 500
    code = "schema_error"


def _dict_factory(cursor: sqlite3.Cursor, values: tuple[Any, ...]) -> Row:
    return {column[0]: value for column, value in zip(cursor.description, values, strict=True)}


class Database:
    def __init__(self, path: Path) -> None:
        self.path = path
        self._local = threading.local()
        self._write_lock = threading.RLock()
        self._all: list[tuple[threading.Thread, sqlite3.Connection]] = []
        self._all_lock = threading.Lock()
        self._closed = False

    # -- connections -----------------------------------------------------------------------------

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=30, isolation_level=None, check_same_thread=False)
        conn.row_factory = _dict_factory
        for pragma in (
            "journal_mode=WAL",
            "synchronous=NORMAL",
            "foreign_keys=ON",
            "busy_timeout=30000",
            "temp_store=MEMORY",
            "cache_size=-16000",
            "secure_delete=ON",  # freed pages may have held names, tokens or face data
        ):
            conn.execute(f"PRAGMA {pragma}")
        return conn

    @property
    def conn(self) -> sqlite3.Connection:
        conn = getattr(self._local, "conn", None)
        if conn is None:
            if self._closed:
                raise SchemaError("The database is closed.")
            conn = self._connect()
            self._local.conn = conn
            with self._all_lock:
                alive = []
                for thread, other in self._all:
                    if thread.is_alive():
                        alive.append((thread, other))
                    else:
                        other.close()
                alive.append((threading.current_thread(), conn))
                self._all = alive
        return conn

    def close(self) -> None:
        self._closed = True
        with self._all_lock:
            for _, conn in self._all:
                conn.close()
            self._all.clear()
        self._local = threading.local()

    # -- queries ---------------------------------------------------------------------------------

    def all(self, sql: str, params: Params = ()) -> list[Row]:
        return self.conn.execute(sql, params).fetchall()

    def one(self, sql: str, params: Params = ()) -> Row | None:
        return self.conn.execute(sql, params).fetchone()

    def value(self, sql: str, params: Params = ()) -> Any:
        row = self.conn.execute(sql, params).fetchone()
        return next(iter(row.values())) if row else None

    def column(self, sql: str, params: Params = ()) -> list[Any]:
        return [next(iter(row.values())) for row in self.conn.execute(sql, params)]

    @contextmanager
    def write(self) -> Iterator[sqlite3.Connection]:
        """A write transaction. Nested use joins the outer transaction."""
        with self._write_lock:
            conn = self.conn
            if conn.in_transaction:
                yield conn
                return
            conn.execute("BEGIN IMMEDIATE")
            try:
                yield conn
            except BaseException:
                conn.execute("ROLLBACK")
                raise
            conn.execute("COMMIT")

    def execute(self, sql: str, params: Params = ()) -> int:
        with self.write() as conn:
            return conn.execute(sql, params).rowcount

    def insert(self, table: str, values: Row, *, or_ignore: bool = False) -> bool:
        columns = ", ".join(values)
        marks = ", ".join(f":{c}" for c in values)
        verb = "INSERT OR IGNORE" if or_ignore else "INSERT"
        with self.write() as conn:
            return conn.execute(f"{verb} INTO {table} ({columns}) VALUES ({marks})", values).rowcount > 0

    def update(self, table: str, key: Any, values: Row, *, key_column: str = "id") -> int:
        if not values:
            return 0
        sets = ", ".join(f"{c} = :{c}" for c in values)
        with self.write() as conn:
            return conn.execute(
                f"UPDATE {table} SET {sets} WHERE {key_column} = :__key", {**values, "__key": key}
            ).rowcount

    def many(self, sql: str, rows: Iterable[Params]) -> None:
        with self.write() as conn:
            conn.executemany(sql, rows)

    # -- migrations ------------------------------------------------------------------------------

    def migrate(self) -> list[int]:
        """Apply pending migrations in order; each runs in its own transaction."""
        conn = self.conn
        conn.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations "
            "(version INTEGER PRIMARY KEY, name TEXT NOT NULL, applied_at INTEGER NOT NULL)"
        )
        done = set(self.column("SELECT version FROM schema_migrations"))
        available = migrations()
        newest = max(available)
        if done and max(done) > newest:
            raise SchemaError(
                "This library was created by a newer version of Memento. Update the app to open it."
            )
        applied = []
        for version, (name, sql) in sorted(available.items()):
            if version in done:
                continue
            script = f"BEGIN IMMEDIATE;\n{sql}\n;INSERT INTO schema_migrations VALUES ({version}, '{name}', {now_ms()});\nCOMMIT;"
            try:
                conn.executescript(script)
            except sqlite3.Error as exc:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise SchemaError(f"Database migration {name} failed: {exc}") from exc
            applied.append(version)
        return applied

    def integrity_check(self) -> bool:
        return self.value("PRAGMA quick_check") == "ok" and not self.all("PRAGMA foreign_key_check")


def migrations() -> dict[int, tuple[str, str]]:
    found = {}
    for entry in resources.files(__package__).joinpath("migrations").iterdir():
        match = re.fullmatch(r"(\d{4})_([a-z0-9_]+)\.sql", entry.name)
        if match:
            found[int(match[1])] = (match[2], entry.read_text("utf-8"))
    return found


def marks(items: Sequence[Any]) -> str:
    return ",".join("?" * len(items))


def chunked(items: Sequence[Any], size: int = 500) -> Iterator[Sequence[Any]]:
    for start in range(0, len(items), size):
        yield items[start : start + size]
