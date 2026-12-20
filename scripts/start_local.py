"""Start both local development services and stop them together."""

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    load_dotenv(ROOT / ".env")
    node = shutil.which("node")
    vite = ROOT / "frontend" / "node_modules" / "vite" / "bin" / "vite.js"
    if node is None or not vite.is_file():
        print("Node.js and the installed frontend dependencies are required.", file=sys.stderr)
        return 1

    backend_host = os.environ.get("BACKEND_HOST", "127.0.0.1")
    backend_port = os.environ.get("BACKEND_PORT", "8000")
    frontend_port = os.environ.get("FRONTEND_PORT", "5173")
    try:
        if not all(1 <= int(port) <= 65535 for port in (backend_port, frontend_port)):
            raise ValueError
    except ValueError:
        print("BACKEND_PORT and FRONTEND_PORT must be valid port numbers.", file=sys.stderr)
        return 1

    processes: list[subprocess.Popen] = []
    try:
        processes.append(
            subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "uvicorn",
                    "app.main:app",
                    "--host",
                    backend_host,
                    "--port",
                    backend_port,
                ],
                cwd=ROOT / "backend",
            )
        )
        processes.append(subprocess.Popen([node, str(vite)], cwd=ROOT / "frontend"))
        print(f"Frontend: http://127.0.0.1:{frontend_port}", flush=True)
        print(f"Backend:  http://{backend_host}:{backend_port}/api/health", flush=True)
        while True:
            for process in processes:
                if process.poll() is not None:
                    print("A service exited. Stopping local services.", file=sys.stderr)
                    return process.returncode or 1
            time.sleep(0.5)
    except KeyboardInterrupt:
        return 0
    except OSError as exc:
        print(f"Could not start services: {exc}", file=sys.stderr)
        return 1
    finally:
        for process in processes:
            if process.poll() is None:
                process.terminate()
        for process in processes:
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


if __name__ == "__main__":
    raise SystemExit(main())
