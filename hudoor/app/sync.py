import logging
import threading
from time import perf_counter
from unicodedata import normalize
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.dialects.postgresql import insert as pg_insert

from . import config as cfg
from .db import Session, Employee, Shift, Device, Roster, Punch, History, DEPTS
from . import terminals as zk

gate = threading.Lock()
logger = logging.getLogger("uvicorn.error")

def clean(value):
    if value is None:
        return ""
    if isinstance(value, bytes):
        value = value.decode("UTF-8")
    return normalize("NFC", str(value)).replace("\x00","").strip()

def code_of(row):
    code = clean(row.user_id)
    if not code or len(code)>64 or "\ufffd" in code:
        raise ValueError("Invalid terminal user ID")
    return code

def optional_int(row,field):
    value = getattr(row,field,None)
    return int(value) if value is not None else None

def insert_events(session, rows):
    """Core executemany avoids per-row ORM allocations and SQLite variable limits."""
    if not rows:
        return 0
    backend = session.get_bind().dialect.name
    dialect = sqlite_insert if backend=="sqlite" else pg_insert
    stmt = dialect(Punch.__table__).on_conflict_do_nothing(
        index_elements=["device_id","employee_code","punch_time"])
    conn = session.connection()
    total = 0
    for start in range(0,len(rows),2000):
        part = rows[start:start+2000]
        if backend=="sqlite":
            before = conn.exec_driver_sql("SELECT total_changes()").scalar_one()
            conn.execute(stmt,part)
            total += conn.exec_driver_sql("SELECT total_changes()").scalar_one()-before
        else:
            total += len(conn.execute(stmt.returning(Punch.id),part).all())
    return total

def ingest(s,d,buf,lo=None,hi=None):
    rows = []
    users = {code_of(u):u for u in buf.users}
    first = {}
    for event in buf.events:
        at = event.timestamp
        day = at.date()
        if (lo and day<lo) or (hi and day>hi):
            continue
        code = code_of(event)
        first[code] = min(day,first.get(code,day))
        verify = optional_int(event,"verify_mode")
        status = optional_int(event,"status")
        punch = optional_int(event,"punch")
        method_code = verify if verify is not None else (status if cfg.SOURCE=="status" else punch)
        rows.append(dict(device_id=d.id,employee_code=code,punch_time=at,
                         verify_mode=verify,status=status,punch=punch,
                         method=cfg.VERIFY.get(method_code,"unknown"),
                         uid=clean(getattr(event,"uid",None)) or None))
    shift_id = s.scalar(select(Shift.id).order_by(Shift.id).limit(1))
    employees = {e.code:e for e in s.scalars(select(Employee))}
    registered = {r.employee_code:r for r in s.scalars(
        select(Roster).where(Roster.device_id==d.id))}
    links = []
    today = cfg.now().date()
    for code in sorted(users.keys() | first.keys()):
        user = users.get(code)
        name = clean(getattr(user,"name",""))
        if "\ufffd" in name:
            raise ValueError("Invalid UTF-8 for employee "+code)
        e = employees.get(code)
        if e is None:
            since = first.get(code,today)
            e = Employee(code=code,name=name or code,shift_id=shift_id,
                         since=since,home_id=d.id)
            if cfg.MOCK and code.isdecimal():
                e.department = DEPTS[(int(code)-1001)%len(DEPTS)]
            s.add(e)
        elif not e.edited:
            if name and (e.home_id==d.id or e.name==code):
                e.name = name
            if code in first:
                e.since = min(e.since,first[code])
        r = registered.get(code)
        if r is None:
            r = Roster(employee_code=code,device_id=d.id,device_name="")
            links.append(r)
        if user is not None:
            r.device_name = name
            r.privilege = optional_int(user,"privilege")
    d.serial = buf.serial
    s.flush()
    s.add_all(links)
    s.flush()
    return len(rows),insert_events(s,rows)

def one(d,source,lo=None,hi=None):
    started = perf_counter()
    with Session.begin() as s:
        h = History(device_id=d.id,name=d.name,source=source,started=cfg.now(),
                    period=f"{lo or '…'} / {hi or '…'}" if lo or hi else "الكل")
        s.add(h)
    fetched = 0
    try:
        buf = zk.read(d)
        fetched = len(buf.events)
        with Session.begin() as s:
            stored = s.get(Device,d.id)
            record = s.get(History,h.id)
            record.fetched = fetched
            record.selected,record.inserted = ingest(s,stored,buf,lo,hi)
            record.state = "ok"
            record.finished = cfg.now()
            record.duration = round(perf_counter()-started,3)
    except Exception as exc:
        reason = (type(exc).__name__ + ": database transaction failed" if isinstance(exc,SQLAlchemyError)
                  else zk.describe(exc))
        logger.error("Terminal %s sync failed: %s",d.id,reason)
        with Session.begin() as s:
            record = s.get(History,h.id)
            record.state = "error"
            record.fetched = fetched
            record.finished = cfg.now()
            record.error = reason[:4000]
            record.duration = round(perf_counter()-started,3)

def run(source="scheduled",lo=None,hi=None,device_id=None,reserved=False):
    if not reserved and not gate.acquire(blocking=False):
        logger.warning("Skipped %s sync: device busy",source)
        return False
    try:
        query = select(Device).where(Device.active.is_(True)).order_by(Device.id)
        if cfg.DESKTOP and source=="scheduled":
            # A new preset is never polled in the background until it has been identified.
            query = query.where(Device.serial.is_not(None), Device.serial!="")
        if device_id:
            query = query.where(Device.id==device_id)
        with Session() as s:
            devices = s.scalars(query).all()
        for d in devices:
            if d.needs_key:
                continue
            try:
                one(d,source,lo,hi)
            except Exception:
                logger.exception("History write failed for terminal %s",d.id)
        return True
    finally:
        gate.release()
