"""Create a new, consistent SQLite backup, including committed WAL changes."""
from pathlib import Path
import os
import sqlite3
from sqlalchemy.engine import make_url
from app import config as cfg

def backup():
    url = make_url(cfg.URL)
    if url.get_backend_name()!="sqlite" or not url.database:
        raise SystemExit("Use PostgreSQL backup tools for this URL")
    current = Path(url.database).resolve(strict=True)
    directory = current.parent/"backups"
    directory.mkdir(mode=0o700,exist_ok=True)
    dest = directory/(current.stem+cfg.now().strftime("-%Y%m%d-%H%M%S.sqlite3"))
    os.close(os.open(dest,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600))
    src = sqlite3.connect(current.as_uri()+"?mode=ro",uri=True)
    out = sqlite3.connect(dest)
    try:
        src.backup(out,pages=512,sleep=0.05)
        if out.execute("PRAGMA integrity_check").fetchone()[0]!="ok":
            raise RuntimeError("Integrity check failed")
        print(dest)
    finally:
        out.close()
        src.close()

if __name__=="__main__":
    backup()
