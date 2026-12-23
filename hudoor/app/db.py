from datetime import date, datetime, time
from cryptography.fernet import InvalidToken
from sqlalchemy import (Date, DateTime, ForeignKey, Index, String, Time,
                        UniqueConstraint, create_engine, event, update, select)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column as col, sessionmaker

from . import config as cfg

sqlite = cfg.URL.startswith("sqlite")
engine = create_engine(cfg.URL, pool_pre_ping=True, hide_parameters=True, connect_args=(
    {"check_same_thread":False,"timeout":30} if sqlite else {}))

if sqlite:
    @event.listens_for(engine, "connect")
    def sqlite_settings(connection, _):
        connection.execute("PRAGMA busy_timeout=30000")
        mode = connection.execute("PRAGMA journal_mode=WAL").fetchone()[0]
        if mode.lower() != "wal":
            raise RuntimeError("Use a local file database supporting WAL")
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("PRAGMA synchronous=NORMAL")

Session = sessionmaker(bind=engine, expire_on_commit=False)

class Base(DeclarativeBase):
    pass

class Installation(Base):
    __tablename__ = "installation"
    id: Mapped[int] = col(primary_key=True)
    mode: Mapped[str]
    timezone: Mapped[str]
    version: Mapped[int] = col(default=1)

class SitePreset(Base):
    __tablename__ = "site_presets"
    name: Mapped[str] = col(String(64), primary_key=True)


class Device(Base):
    __tablename__ = "devices"
    __table_args__ = (UniqueConstraint("ip","port"),)
    id: Mapped[int] = col(primary_key=True)
    name: Mapped[str] = col(String(100), unique=True)
    model: Mapped[str] = col(default="ZKTeco iFace950 Plus")
    ip: Mapped[str]
    port: Mapped[int] = col(default=4370)
    secret: Mapped[str]
    branch: Mapped[str]
    active: Mapped[bool] = col(default=True)
    offset: Mapped[int] = col(default=0)
    serial: Mapped[str | None] = col(unique=True)

    @property
    def needs_key(self):
        """Unreadable saved credentials are never retried or replaced by a default."""
        if not cfg.DESKTOP:
            return False
        try:
            cfg.CIPHER.decrypt(self.secret.encode())
        except InvalidToken:
            return True
        return False

class Shift(Base):
    __tablename__ = "shifts"
    id: Mapped[int] = col(primary_key=True)
    name: Mapped[str] = col(unique=True)
    start: Mapped[time] = col(Time)
    end: Mapped[time] = col(Time)
    grace: Mapped[int] = col(default=15)

class Employee(Base):
    __tablename__ = "employees"
    code: Mapped[str] = col(String(64), primary_key=True)
    name: Mapped[str]
    department: Mapped[str] = col(default="غير محدد")
    shift_id: Mapped[int] = col(ForeignKey("shifts.id"))
    home_id: Mapped[int | None] = col(ForeignKey("devices.id"))
    since: Mapped[date] = col(Date)
    active: Mapped[bool] = col(default=True)
    edited: Mapped[bool] = col(default=False)

class Roster(Base):
    __tablename__ = "device_users"
    device_id: Mapped[int] = col(ForeignKey("devices.id"), primary_key=True)
    employee_code: Mapped[str] = col(ForeignKey("employees.code"), primary_key=True)
    privilege: Mapped[int | None]
    device_name: Mapped[str]

class Punch(Base):
    __tablename__ = "raw_punches"
    __table_args__ = (
        UniqueConstraint("device_id","employee_code","punch_time",name="uq_terminal_event"),
        Index("ix_range","punch_time","employee_code"),
        Index("ix_employee_time","employee_code","punch_time"),
    )
    id: Mapped[int] = col(primary_key=True)
    device_id: Mapped[int] = col(ForeignKey("devices.id"))
    employee_code: Mapped[str] = col(ForeignKey("employees.code"))
    punch_time: Mapped[datetime] = col(DateTime)
    verify_mode: Mapped[int | None]
    status: Mapped[int | None]
    punch: Mapped[int | None]
    method: Mapped[str]
    uid: Mapped[str | None]

class Holiday(Base):
    __tablename__ = "holidays"
    day: Mapped[date] = col(Date,primary_key=True)
    name: Mapped[str]

class History(Base):
    __tablename__ = "sync_history"
    id: Mapped[int] = col(primary_key=True)
    device_id: Mapped[int | None] = col(ForeignKey("devices.id", ondelete="SET NULL"))
    name: Mapped[str]
    started: Mapped[datetime] = col(DateTime)
    finished: Mapped[datetime | None]
    source: Mapped[str]
    fetched: Mapped[int] = col(default=0)
    selected: Mapped[int] = col(default=0)
    inserted: Mapped[int] = col(default=0)
    duration: Mapped[float] = col(default=0)
    state: Mapped[str] = col(default="running")
    error: Mapped[str] = col(default="")
    period: Mapped[str] = col(default="")

DEPTS = ["تقنية المعلومات","العمليات","الحسابات","الدعم"]
BRANCHES = ["الموقع الرئيسي","الفرع الثاني"]

def seed_desktop(s):
    """Apply once, respecting edits, later deletions, and previously enrolled devices."""
    marker = "desktop-iface950plus-1"
    if s.get(SitePreset,marker) is not None:
        return
    device = s.scalar(select(Device).where(Device.ip == cfg.TERMINAL_IP,
                                             Device.port == cfg.TERMINAL_PORT))
    if not device:
        # A display-name collision must never move an existing terminal or its history.
        name, suffix = "Terminal", 1
        while s.scalar(select(Device.id).where(Device.name==name)) is not None:
            suffix += 1
            name = "Terminal (" + str(suffix) + ")"
        s.add(Device(name=name, model="ZKTeco iFace950 Plus", branch="الموقع الرئيسي",
                     ip=cfg.TERMINAL_IP, port=cfg.TERMINAL_PORT, active=True,
                     secret=cfg.CIPHER.encrypt(b"0").decode()))
    s.add(SitePreset(name=marker))


def bootstrap():
    Base.metadata.create_all(engine)
    with Session.begin() as s:
        meta = s.get(Installation,1)
        if meta:
            if (meta.mode,meta.timezone,meta.version) != (cfg.MODE,str(cfg.TZ),1):
                raise RuntimeError("Mode, timezone or schema differs. Select the correct database.")
        else:
            s.add(Installation(id=1,mode=cfg.MODE,timezone=str(cfg.TZ)))
            s.add(Shift(name="الدوام الصباحي",start=time(8,30),end=time(16,30),grace=15))
            if cfg.MOCK:
                for i, branch in enumerate(BRANCHES):
                    s.add(Device(name=("البوابة الرئيسية","بوابة الإدارة")[i],
                                 ip=f"192.0.2.{10+i}",branch=branch,offset=120*i,
                                 secret=cfg.CIPHER.encrypt(b"0").decode()))
        if cfg.DESKTOP and not cfg.MOCK and cfg.TERMINAL_IP:
            seed_desktop(s)
        s.execute(update(History).where(History.state=="running").values(
            state="error",finished=cfg.now(),error="توقفت الخدمة أثناء المزامنة. أعد المحاولة وتحقق من الجهاز."))
        return meta is None
