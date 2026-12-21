"""Run Trace Machine for development. No Postgres and no .env needed.

    .\\dev              start the app and open it in a browser
    .\\dev test         run the tests (extra arguments go to pytest)
    .\\dev reset        erase the development data

Everything it saves lives in instance/dev, apart from your real database and
images. It never calls OpenAI, even if .env has a key.
"""

import os
import shutil
import socket
import sys
import threading
import time
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "instance" / "dev"
HOST = "127.0.0.1"
# Flask restarts this script in a child process whenever code changes.
RESTARTED = os.environ.get("WERKZEUG_RUN_MAIN") == "true"

# These win over .env, which the app reads when it is imported.
os.environ.update(
    DATABASE_URL=f"sqlite:///{(DATA / 'dev.sqlite').as_posix()}",
    SECRET_KEY="dev",  # Also turns rate limits off.
    LIMITER_STORAGE_URL="memory://",
    PROXY_FIX_ENABLED="false",
    OPENAI_API_KEY="",
)
sys.path.insert(0, str(ROOT))


def listening(port):
    with socket.socket() as probe:
        probe.settimeout(0.3)
        return probe.connect_ex((HOST, port)) == 0


def open_when_ready(port):
    for _ in range(240):
        if listening(port):
            webbrowser.open(f"http://{HOST}:{port}/")
            return
        time.sleep(0.25)


def outdated_tables(db):
    """Tables whose saved columns no longer match the models."""
    saved = db.inspect(db.engine)
    return [
        name for name, table in db.metadata.tables.items()
        if {column["name"] for column in saved.get_columns(name)} != set(table.columns.keys())
    ]


def start(browser):
    from veracity import create_app, db

    DATA.mkdir(parents=True, exist_ok=True)
    app = create_app({
        "INSTANCE_PATH": str(DATA),
        # The watermark model is about 95 MB, so share one download.
        "TRUSTMARK_MODEL_DIR": str(ROOT / "instance" / "models" / "trustmark"),
    })
    with app.app_context():
        db.create_all()
        if outdated := outdated_tables(db):
            sys.exit(f"The database models changed ({', '.join(outdated)}). Run: .\\dev reset")

    if not RESTARTED:
        port = next((port for port in range(5000, 5010) if not listening(port)), None)
        if port is None:
            sys.exit("Ports 5000 to 5009 are all in use. Close another server first.")
        os.environ["DEV_PORT"] = str(port)
        print(f"\nTrace Machine: http://{HOST}:{port}/   Ctrl+C stops it.\nData: {DATA}\n", flush=True)
        if browser:
            threading.Thread(target=open_when_ready, args=(port,), daemon=True).start()
    app.run(host=HOST, port=int(os.environ["DEV_PORT"]), debug=True, load_dotenv=False)


def main(command="start", *rest):
    if command in ("start", "--no-browser"):
        start(browser=command == "start" and "--no-browser" not in rest)
    elif command == "test":
        import pytest

        sys.exit(pytest.main([*(rest or ["-q", "-n", "4", str(ROOT / "tests")])]))
    elif command == "reset":
        try:
            # Windows locks the database while the app runs, so this goes first.
            (DATA / "dev.sqlite").unlink(missing_ok=True)
        except PermissionError:
            sys.exit("The app is still running. Stop it with Ctrl+C, then try again.")
        if DATA.exists():
            shutil.rmtree(DATA)
        print("Development data erased.")
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(*sys.argv[1:])
