"""Run the bundled server using the operator's real Hudoor profile on this PC."""
from __future__ import annotations

import argparse
import getpass
import json
import os
from pathlib import Path
import secrets
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import webbrowser
from urllib.request import build_opener, ProxyHandler

HERE = Path(__file__).resolve().parent
CODE = HERE / "hudoor"
NEW = Path(os.getenv("LOCALAPPDATA", Path.home() / ".local" / "share")) / "Hudoor" / "Desktop" / "Live"


def choose_home(path):
    if path:
        project = Path(path).expanduser().resolve()
        for p in (project, project / "hudoor"):
            if (p / ".env").is_file() and ((p / "app" / "main.py").is_file() or p == NEW):
                return p
        raise RuntimeError("Drop the old hudoor folder containing .env onto START_LIVE.cmd.")
    # Only reuse profiles explicitly selected for this desktop package.
    selection = HERE / "selected-profile.txt"
    if selection.exists():
        p = Path(selection.read_text(encoding="utf-8").strip())
        if not (p / ".env").is_file():
            raise RuntimeError("Saved profile moved. Drop the original hudoor folder onto START_LIVE.cmd.")
        return p.resolve()
    if (NEW / ".env").is_file():
        return NEW.resolve()
    if any((NEW / "data" / name).exists() for name in ("live.sqlite3", "mock.sqlite3")):
        raise RuntimeError(f"Missing .env in {NEW}. Restore the original .env before starting.")
    if not sys.stdin.isatty():
        raise RuntimeError("No existing profile. Start from a Windows console.")
    print("Old project not found. If you have an account, close this window and drag")
    print("your old hudoor folder onto START_LIVE.cmd to keep your password and data.")
    if input("For a NEW live installation only, type NEW: ").strip() != "NEW":
        raise RuntimeError("No files changed.")
    return NEW.resolve()


def start_runtime(home):
    old_python = home / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    bundled_python = HERE / ".venv-live" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    interpreter = old_python if old_python.is_file() else bundled_python
    if not interpreter.is_file():
        print("Preparing Python environment...", flush=True)
        subprocess.run([sys.executable, "-I", "-m", "venv", str(HERE/".venv-live")], check=True)
    return subprocess.call([str(interpreter), "-I", str(HERE/"live.py"), "--profile", str(home)])


def install_if_needed():
    from importlib.util import find_spec
    names = ("uvicorn", "fastapi", "sqlalchemy", "jinja2", "multipart", "dotenv", "itsdangerous",
             "cryptography", "apscheduler", "openpyxl", "zk", "tzdata", "six", "future")
    if not all(find_spec(n) is not None for n in names):
        print("Installing Hudoor dependencies. Internet access may be needed.", flush=True)
        subprocess.run([sys.executable, "-I", "-m", "pip", "install", "-r",
                        str(CODE/"requirements.txt")], check=True)


def new_profile(home):
    from configure import password_hash
    from cryptography.fernet import Fernet
    if home != NEW.resolve() or (home / "data" / "live.sqlite3").exists() or not sys.stdin.isatty():
        raise RuntimeError("Original .env missing. Existing installations need their original key.")
    print("Create a password for admin. Typing is hidden.")
    while True:
        pw = getpass.getpass("Password (12+ characters): ")
        if len(pw) >= 12 and pw.strip() and getpass.getpass("Repeat password: ") == pw:
            break
        print("Use at least 12 characters and enter the same password twice.")
    salt = secrets.token_hex(16)
    config = (CODE / ".env.example").read_text(encoding="utf-8")
    config = config.replace("\nADMIN_HASH=\n", "\nADMIN_HASH=" + salt + "." + password_hash(pw,salt) + "\n")
    config = config.replace("\nSECRET_KEY=\n", "\nSECRET_KEY=" + Fernet.generate_key().decode() + "\n")
    home.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(home / ".env", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as out:
        out.write(config)


def select_database(home, values):
    """Never reuse a demo URL in the LIVE process."""
    from sqlalchemy.engine import make_url
    standard = (home / 'data' / 'live.sqlite3').resolve()
    url = (values.get("DATABASE_URL") or "").strip()
    if not url or (values.get("MOCK_MODE") or "true").strip().lower() == "true":
        return standard
    parsed = make_url(url)
    if parsed.get_backend_name() != 'sqlite' or not parsed.database or parsed.database == ':memory:' or parsed.query:
        raise RuntimeError("This Windows launcher requires a local SQLite profile. Use the original server for a custom database.")
    selected = Path(parsed.database)
    if not selected.is_absolute():
        selected = home / selected
    selected = selected.resolve()
    if selected != standard and not selected.is_file():
        raise RuntimeError("Cannot find the configured live database. Check the original project folder.")
    return selected


def inspect_database(conn, tz, cipher):
    """Check mode and schema before offering any live recovery operation."""
    from cryptography.fernet import InvalidToken
    row = conn.execute("SELECT mode, timezone, version FROM installation WHERE id=1").fetchone()
    if row != ("live", tz, 1):
        raise RuntimeError("Database mode, time zone or schema mismatch. Live startup cancelled.")
    pending = 0
    for key, serial in conn.execute("SELECT secret, serial FROM devices"):
        if (serial or "").upper().startswith("DEMO-"):
            raise RuntimeError("Demo terminal found in the selected database. Check the profile.")
        try:
            cipher.decrypt(key.encode())
        except InvalidToken:
            pending += 1
    return pending


def verified_copy(source, dest):
    from contextlib import closing
    os.close(os.open(dest, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
    with closing(sqlite3.connect(dest)) as snapshot:
        source.backup(snapshot, pages=512, sleep=.05)
        if snapshot.execute("PRAGMA integrity_check").fetchone() != ("ok",):
            raise RuntimeError("Copy failed integrity check. Startup cancelled.")


def recover_copy(conn, original, target, pending, tz, cipher):
    """Make a separate working copy. Never change an unreadable terminal secret here."""
    print("The .env key cannot open saved terminal credentials. Affected devices:", pending)
    print("This happens before the network test. The website password is unchanged.")
    print("Original:", original)
    print("Working copy:", target)
    print("If you have the original matching .env, close this window and keep that profile.")
    print("Otherwise, COPY keeps the original intact and uses a separate LIVE database.")
    print("Use the current admin login. Re-enter affected Comm Keys in Devices.")
    if not sys.stdin.isatty() or input("Type COPY to continue, or press Enter to cancel: ").strip().upper() != "COPY":
        raise RuntimeError("Cancelled. No working copy was created.")
    # Publish only a complete directory. Never replace an earlier working copy.
    with tempfile.TemporaryDirectory(dir=original.parent, prefix=".hudoor-") as tmp:
        stage = Path(tmp) / "DESKTOP"
        stage.mkdir(mode=0o700)
        dest = stage / target.name
        verified_copy(conn, dest)
        from contextlib import closing
        with closing(sqlite3.connect(dest)) as snapshot:
            inspect_database(snapshot, tz, cipher)
            if snapshot.execute("PRAGMA foreign_key_check").fetchone():
                raise RuntimeError("Data links failed verification. Original preserved.")
            with snapshot:
                snapshot.execute("CREATE TABLE desktop_recovery (source_token BLOB NOT NULL)")
                snapshot.execute("INSERT INTO desktop_recovery VALUES (?)",
                                 (cipher.encrypt(original.name.encode("utf-8")),))
        if target.parent.exists() or target.parent.is_symlink():
            raise RuntimeError("A working folder already exists. No files were replaced.")
        stage.rename(target.parent)
    print("LIVE working copy verified. Keep using START_LIVE.cmd in this release.", flush=True)


def prepare_database(original, tz, cipher):
    from contextlib import closing
    from cryptography.fernet import InvalidToken
    folder = "Hudoor-LIVE" if original.name == "live.sqlite3" else original.name + ".Hudoor-LIVE"
    target = original.parent / folder / "live.sqlite3"
    if target.parent.exists() or target.parent.is_symlink():
        if (not target.is_file() or target.parent.is_symlink() or target.is_symlink()
                or (original.exists() and original.samefile(target))):
            raise RuntimeError("Invalid or incomplete LIVE working folder. Restore it before starting.")
        with closing(sqlite3.connect(target.as_uri()+"?mode=ro", uri=True, timeout=8)) as conn:
            row = conn.execute("SELECT source_token FROM desktop_recovery").fetchone()
            try:
                if not row or cipher.decrypt(row[0]) != original.name.encode("utf-8"):
                    raise InvalidToken
            except InvalidToken:
                raise RuntimeError("Working copy and .env do not match. Restore the .env used with COPY.") from None
            inspect_database(conn, tz, cipher)
        return target
    if not original.exists() or not original.stat().st_size:
        return original
    with closing(sqlite3.connect(original.as_uri()+"?mode=ro", uri=True, timeout=8)) as conn:
        pending = inspect_database(conn, tz, cipher)
        if pending:
            recover_copy(conn, original, target, pending, tz, cipher)
            return target
        seen = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='site_presets'").fetchone()
        if not seen:
            backups = original.parent / "backups"
            backups.mkdir(exist_ok=True, mode=0o700)
            dest = backups / ("before-desktop-" + time.strftime("%Y%m%d-%H%M%S") + "-" + secrets.token_hex(3) + ".sqlite3")
            verified_copy(conn, dest)
            print("Saved a backup of the previous live database in", dest, flush=True)
    return original


def apply_profile(home):
    from dotenv import dotenv_values
    from cryptography.fernet import Fernet
    values = dotenv_values(home / ".env", encoding="utf-8-sig", interpolate=False)
    if not values.get("SECRET_KEY") or not values.get("ADMIN_HASH"):
        raise RuntimeError("Incomplete profile. Select the original hudoor folder with its .env.")
    db = select_database(home, values)
    demo = home / "data" / "mock.sqlite3"
    if db.name.lower() == "mock.sqlite3" or (db.exists() and demo.exists() and db.samefile(demo)):
        raise RuntimeError("Refusing to open the demo database.")
    tz = values.get("TZ") or "Asia/Baghdad"
    cipher = Fernet(values["SECRET_KEY"].encode())
    original = db
    db = prepare_database(original, tz, cipher)
    os.environ["HUDOOR_RECOVERED"] = "true" if db != original else "false"
    defaults = dotenv_values(CODE / ".env.example", interpolate=False)
    for name in defaults:
        os.environ[name] = values.get(name) if values.get(name) is not None else defaults[name] or ""
    os.environ.update(MOCK_MODE="false", USE_CDN="false", HUDOOR_PROFILE=str(home),
                      HUDOOR_DESKTOP="true", DATABASE_URL="sqlite:///" + db.as_posix(),
                      ALLOWED_HOSTS="localhost,127.0.0.1", TZ=tz)
    print("Mode: LIVE | Profile:", home, flush=True)
    print("Live database:", db, flush=True)
    print("Add or verify your own terminal in Devices before syncing.", flush=True)
    return db


def launch_browser(server,url,home):
    opener = build_opener(ProxyHandler({}))
    for _ in range(240):
        if server.should_exit:
            return
        if server.started:
            try:
                with opener.open(url+"/health", timeout=2) as r:
                    ok = json.load(r).get("status") == "ok"
                if ok:
                    try:
                        (HERE/"selected-profile.txt").write_text(str(home),encoding="utf-8")
                    except OSError:
                        print("Could not save profile selection. Re-select the same folder next time.")
                    print("LIVE ready:", url+"/login", flush=True)
                    try:
                        webbrowser.open(url+"/login")
                    except (OSError, webbrowser.Error):
                        pass
                    return
            except (OSError,ValueError):
                pass
        time.sleep(.25)


def run(home):
    install_if_needed()
    sys.path.insert(0, str(CODE))
    import uvicorn
    from dotenv import dotenv_values
    env = home / ".env"
    port = int((dotenv_values(env,encoding="utf-8-sig").get("WEB_PORT") if env.is_file() else None) or 8000)
    if not 1 <= port <= 65535:
        raise RuntimeError("Invalid WEB_PORT in the selected profile.")
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        if os.name == "nt":
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        else:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind(("127.0.0.1",port))
        except OSError as e:
            raise RuntimeError(f"Port {port} is busy. Stop the previous Hudoor window with Ctrl+C after any sync finishes, then start LIVE again.") from e
        if not env.is_file():
            new_profile(home)
        db = apply_profile(home)
        os.chdir(home)
        db.parent.mkdir(parents=True,exist_ok=True)
        from app import config as cfg
        from app.main import app
        if cfg.MOCK or cfg.MODE != "live" or not cfg.DESKTOP:
            raise RuntimeError("LIVE required. No demo fallback is allowed.")
        server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, workers=1,
                                              proxy_headers=False,access_log=False))
        url = f"http://127.0.0.1:{port}"
        threading.Thread(target=launch_browser,args=(server,url,home),daemon=True).start()
        print("Keep this window open. Stop with Ctrl+C after synchronization finishes.",flush=True)
        server.run(sockets=[sock])
        if not server.started:
            raise RuntimeError("Server could not start. See the error above.")
    return 0


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("folder",nargs="?")
    cli.add_argument("--profile",type=Path,help=argparse.SUPPRESS)
    args = cli.parse_args()
    if sys.version_info < (3,11):
        raise RuntimeError("Install Python 3.11 or newer.")
    if args.profile is not None:
        return run(args.profile.resolve())
    return start_runtime(choose_home(args.folder))


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(0)
    except Exception as exc:
        print("Hudoor LIVE:", exc, file=sys.stderr)
        sys.exit(1)
