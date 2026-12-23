"""One report iterator shared by the dashboard and the Excel workbook."""
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from math import ceil
from sqlalchemy import select
from .db import Device, Employee, Shift, Holiday, Punch, Roster
from . import config as cfg

STATES = dict(present="حاضر",late="متأخر",early="خروج مبكر",missing="بصمة ناقصة",
              absent="غائب",holiday="عطلة",pending="بانتظار الدوام",open="قيد الدوام")

@dataclass
class Filters:
    start: date
    end: date
    branch: str = ""
    device: int = 0
    employee: str = ""
    department: str = ""
    state: str = ""

    def __post_init__(self):
        if not 0 <= (self.end-self.start).days <= 365:
            raise ValueError("اختر فترة من يوم واحد إلى 366 يوماً")
        if self.start.year<2000 or self.end.year>2099:
            raise ValueError("التاريخ خارج المجال")
        if self.state and self.state not in STATES:
            raise ValueError("حالة غير معروفة")

def accepted(events,minutes):
    previous = None
    for event in events:
        keep = previous is None or event.punch_time-previous > timedelta(minutes=minutes)
        if keep:
            previous = event.punch_time
        yield event,keep

def classify(day,shift,events,holiday,asof,minutes=None,policy=None):
    start = datetime.combine(day,shift.start)
    end = datetime.combine(day,shift.end)
    threshold = start + timedelta(minutes=shift.grace)
    kept = [p for p,k in accepted(events,cfg.DEBOUNCE if minutes is None else minutes) if k]
    first = kept[0].punch_time if kept else None
    last = kept[-1].punch_time if len(kept)>1 else None
    seconds = int((last-first).total_seconds()) if last else 0
    delay = early = 0
    flags = []
    if holiday:
        flags.append("holiday")
    elif not first:
        flags.append("absent" if asof>=end else "pending")
    else:
        if first>threshold:
            baseline = start if (policy or cfg.POLICY)=="full" else threshold
            delay = ceil((first-baseline).total_seconds()/60)
            flags.append("late")
        if asof<end:
            flags.append("open")
        elif last is None:
            flags.append("missing")
        elif last<end:
            early = ceil((end-last).total_seconds()/60)
            flags.append("early")
        if not flags:
            flags.append("present")
    return dict(first=first,last=last,seconds=seconds,delay=delay,early=early,
                flags=flags,methods=list(dict.fromkeys(p.method for p in kept)),
                attended=bool(first and not holiday),workday=not bool(holiday),
                duration=f"{seconds//3600:02}:{seconds//60%60:02}")

def rows(s,f):
    devices = {d.id:d for d in s.scalars(select(Device))}
    shifts = {t.id:t for t in s.scalars(select(Shift))}
    holidays = {h.day:h.name for h in s.scalars(select(Holiday))}
    roster = defaultdict(set)
    if f.device or f.branch:
        for r in s.scalars(select(Roster)):
            roster[r.employee_code].add(r.device_id)
    matching = {i for i,d in devices.items() if (not f.device or i==f.device)
                and (not f.branch or d.branch==f.branch)}
    staff = select(Employee).where(Employee.active.is_(True),Employee.since<=f.end)
    if f.department:
        staff = staff.where(Employee.department==f.department)
    if f.employee:
        staff = staff.where(Employee.code==f.employee)
    people = list(s.scalars(staff.order_by(Employee.code)))
    asof = cfg.now()
    if cfg.MOCK:
        asof = asof.replace(hour=23,minute=59,second=59)
    day = f.end
    while day>=f.start:
        midnight = datetime.combine(day,datetime.min.time())
        query = select(Punch).where(Punch.punch_time>=midnight,
                                    Punch.punch_time<midnight+timedelta(days=1))
        if f.employee:
            query = query.where(Punch.employee_code==f.employee)
        punches = defaultdict(list)
        for p in s.scalars(query.order_by(Punch.punch_time,Punch.id)):
            punches[p.employee_code].append(p)
        holiday = holidays.get(day,"عطلة أسبوعية" if day.weekday() in cfg.WEEKEND else "")
        for e in people:
            if e.since>day:
                continue
            events = punches.get(e.code,[])
            locations = {p.device_id for p in events}
            # Filter by actual visits, falling back to assignments for an empty day.
            if (f.device or f.branch) and not matching.intersection(
                    locations or (roster[e.code] | {e.home_id})):
                continue
            result = classify(day,shifts[e.shift_id],events,holiday,asof)
            if f.state and f.state not in result["flags"]:
                continue
            branches = {devices[i].branch for i in (locations or {e.home_id}) if i in devices}
            yield dict(result,day=day,employee=e,branch="، ".join(sorted(branches)) or "—",
                       holiday=holiday,count=len(events))
        day -= timedelta(days=1)
