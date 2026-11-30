"""Run browser journeys on isolated demo storage and ephemeral loopback ports."""

import os
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def free_port():
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


def wait_ready(url, process):
    for _ in range(100):
        if process.poll() is not None:
            raise RuntimeError("A local test server stopped before becoming ready.")
        try:
            with urllib.request.urlopen(url, timeout=1) as response:
                if response.status == 200:
                    return
        except (OSError, urllib.error.URLError):
            time.sleep(0.1)
    raise RuntimeError("A local test server did not become ready.")


def main():
    api_port, ui_port = free_port(), free_port()
    api_url, ui_url = f"http://127.0.0.1:{api_port}", f"http://localhost:{ui_port}"
    # Each run owns its own directory; never migrate or reset a developer database.
    from tempfile import TemporaryDirectory

    with TemporaryDirectory(prefix="wellahead-e2e-") as temporary:
        env = {
            **os.environ,
            "APP_MODE": "demo",
            "DATABASE_URL": f"sqlite:///{temporary}/demo.db",
            "APP_ORIGIN": ui_url,
            "API_ORIGIN": api_url,
            "LLM_BACKEND": "disabled",
            "VITE_API_TARGET": api_url,
            "PLAYWRIGHT_BASE_URL": ui_url,
        }
        subprocess.run(
            [sys.executable, "-m", "alembic", "upgrade", "head"],
            cwd=ROOT / "backend",
            env=env,
            check=True,
        )
        processes = []
        try:
            processes.append(
                subprocess.Popen(
                    [
                        sys.executable,
                        "-m",
                        "uvicorn",
                        "tests.e2e_app:create_e2e_app",
                        "--factory",
                        "--host",
                        "127.0.0.1",
                        "--port",
                        str(api_port),
                        "--no-access-log",
                    ],
                    cwd=ROOT / "backend",
                    env=env,
                )
            )
            processes.append(
                subprocess.Popen(
                    [
                        "npm",
                        "run",
                        "dev",
                        "--",
                        "--host",
                        "127.0.0.1",
                        "--port",
                        str(ui_port),
                        "--strictPort",
                    ],
                    cwd=ROOT / "frontend",
                    env=env,
                )
            )
            wait_ready(f"{api_url}/api/health", processes[0])
            wait_ready(ui_url, processes[1])
            return subprocess.run(
                ["npm", "run", "test:e2e"], check=False, cwd=ROOT / "frontend", env=env
            ).returncode
        finally:
            for process in processes:
                process.terminate()
            for process in processes:
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()


if __name__ == "__main__":
    raise SystemExit(main())
