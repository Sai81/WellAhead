import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

MIGRATIONS = Path(__file__).with_name("migrations")


@contextmanager
def transaction(path: Path, *, write: bool = False) -> Iterator[sqlite3.Connection]:
    with contextmanager_connection(path) as db:
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        try:
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise


@contextmanager
def contextmanager_connection(path: Path) -> Iterator[sqlite3.Connection]:
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    try:
        db.execute("PRAGMA foreign_keys = ON")
        yield db
    finally:
        db.close()


def migrate(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with transaction(path, write=True) as db:
        version = db.execute("PRAGMA user_version").fetchone()[0]
        migrations = sorted(MIGRATIONS.glob("[0-9][0-9][0-9]_*.sql"))
        if version > len(migrations):
            raise RuntimeError("The database schema is newer than this app.")
        for index, file in enumerate(migrations, start=1):
            if index <= version:
                continue
            statement = ""
            for line in file.read_text().splitlines(keepends=True):
                statement += line
                if sqlite3.complete_statement(statement):
                    db.execute(statement)
                    statement = ""
            if statement.strip():
                raise RuntimeError(f"Incomplete migration: {file.name}")
            db.execute(f"PRAGMA user_version = {index}")
