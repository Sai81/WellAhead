from pathlib import Path

from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker


def make_database(url: str):
    path = Path(url.removeprefix("sqlite:///"))
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    app_var = Path(__file__).resolve().parents[2] / "var"
    if path.parent.resolve().is_relative_to(app_var.resolve()):
        app_var.chmod(0o700)
        path.parent.chmod(0o700)
    engine = create_engine(
        url, hide_parameters=True, connect_args={"check_same_thread": False, "timeout": 10}
    )

    @event.listens_for(engine, "connect")
    def sqlite_setup(connection, _):
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("PRAGMA secure_delete=ON")
        connection.execute("PRAGMA journal_mode=DELETE")

    # Create with owner-only permissions before SQLite opens the file.
    if not path.exists():
        path.touch(mode=0o600)
    else:
        path.chmod(0o600)
    return engine, sessionmaker(engine, expire_on_commit=False)
