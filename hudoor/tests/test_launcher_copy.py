"""Data safety of the Windows launcher's opt-in working copy, without a network."""
import importlib.util
from contextlib import closing
from pathlib import Path
import sqlite3
import pytest
from cryptography.fernet import Fernet

path = Path(__file__).resolve().parents[2] / "live.py"
if not path.exists():
    pytest.skip("Windows launcher not bundled here", allow_module_level=True)
spec = importlib.util.spec_from_file_location("hudoor_launcher", path)
launcher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(launcher)
TZ = "Asia/Baghdad"


@pytest.fixture
def original(tmp_path, monkeypatch):
    db = tmp_path / "live.sqlite3"
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("CREATE TABLE installation(id,mode,timezone,version)")
        conn.execute("INSERT INTO installation VALUES (1,'live',?,1)", (TZ,))
        conn.execute("CREATE TABLE devices(secret,serial)")
        conn.execute("INSERT INTO devices VALUES (?, 'ZK001')",
                     (Fernet(Fernet.generate_key()).encrypt(b'42').decode(),))
        conn.execute("CREATE TABLE raw_punches(employee_code)")
        conn.execute("INSERT INTO raw_punches VALUES ('00072')")
    monkeypatch.setattr(launcher.sys, "stdin", type("Console", (), {"isatty":lambda self:True})())
    return db


def test_working_copy_preserves_history_and_restart(original, monkeypatch):
    key = Fernet(Fernet.generate_key())
    monkeypatch.setattr("builtins.input", lambda prompt:"COPY")
    first = original.read_bytes()
    copy = launcher.prepare_database(original,TZ,key)
    assert copy == original.parent / "Hudoor-LIVE" / "live.sqlite3"
    assert first == original.read_bytes()
    with closing(sqlite3.connect(copy)) as db, db:
        assert db.execute("SELECT * FROM raw_punches").fetchall() == [('00072',)]
        db.execute("INSERT INTO raw_punches VALUES ('00073')")
    monkeypatch.setattr("builtins.input", lambda _: pytest.fail("No second copy"))
    assert launcher.prepare_database(original,TZ,key) == copy
    with closing(sqlite3.connect(copy)) as db:
        assert db.execute("SELECT count(*) FROM raw_punches").fetchone()[0] == 2
    assert first == original.read_bytes()
    with pytest.raises(RuntimeError,match="do not match"):
        launcher.prepare_database(original,TZ,Fernet(Fernet.generate_key()))


def test_copy_includes_committed_wal(original,monkeypatch):
    monkeypatch.setattr("builtins.input", lambda prompt:"COPY")
    with closing(sqlite3.connect(original)) as writer:
        writer.execute("INSERT INTO raw_punches VALUES ('00083')")
        writer.commit()
        assert Path(str(original)+"-wal").stat().st_size > 0
        copy = launcher.prepare_database(original,TZ,Fernet(Fernet.generate_key()))
        with closing(sqlite3.connect(copy)) as db:
            assert db.execute("SELECT * FROM raw_punches").fetchall() == [('00072',), ('00083',)]


@pytest.mark.parametrize("answer", ["", "NEW", "cancel"])
def test_cancel_does_not_change_files(original, monkeypatch, answer):
    first = original.read_bytes()
    monkeypatch.setattr("builtins.input", lambda prompt:answer)
    with pytest.raises(RuntimeError, match="Cancelled"):
        launcher.prepare_database(original,TZ,Fernet(Fernet.generate_key()))
    assert original.read_bytes() == first
    assert not (original.parent / "Hudoor-LIVE").exists()


def test_refuse_incompatible_and_demo_before_copy(original,monkeypatch):
    monkeypatch.setattr("builtins.input", lambda _:pytest.fail("No prompt for demo"))
    key = Fernet(Fernet.generate_key())
    with pytest.raises(RuntimeError,match="Database mode"):
        launcher.prepare_database(original,"UTC",key)
    with closing(sqlite3.connect(original)) as db, db:
        db.execute("UPDATE devices SET serial='DEMO-1'")
    with pytest.raises(RuntimeError,match="Demo terminal"):
        launcher.prepare_database(original,TZ,key)
    assert not (original.parent / "Hudoor-LIVE").exists()


def test_incomplete_copy_does_not_replace_data(original,monkeypatch):
    def fail_copy(source, dest):
        dest.write_bytes(b"interrupted")
        raise OSError("test interruption")
    monkeypatch.setattr("builtins.input", lambda prompt:"COPY")
    monkeypatch.setattr(launcher,"verified_copy",fail_copy)
    first = original.read_bytes()
    with pytest.raises(OSError,match="interruption"):
        launcher.prepare_database(original,TZ,Fernet(Fernet.generate_key()))
    assert first == original.read_bytes()
    assert not (original.parent / "Hudoor-LIVE").exists()
    assert not list(original.parent.glob(".hudoor-*"))
