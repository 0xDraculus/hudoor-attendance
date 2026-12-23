from datetime import datetime,timedelta,date
from io import BytesIO
import re
from time import perf_counter
from types import SimpleNamespace as Item
from openpyxl import load_workbook
from sqlalchemy import func,select,text

from app import sync,terminals,config as cfg
from app.db import Session,Device,Employee,History,Punch,Roster,Holiday
from app.report import rows, Filters

def token(response):
    return re.search(r'name="csrf" value="([^"]+)"',response.text).group(1)

def sign_in(client):
    login = client.get("/login")
    dashboard = client.post("/login",data={"csrf":token(login),"user":"admin","password":"sample-for-tests"})
    assert dashboard.status_code==200 and "نظرة عامة" in dashboard.text
    return token(dashboard)

def test_login_crud_and_reports(http):
    assert http.get("/",follow_redirects=False).status_code==303
    assert http.get("/health").json()=={"status":"ok"}
    csrf = sign_in(http)
    assert http.post("/sync",data={"csrf":"wrong"}).status_code==403
    for path in ("/devices","/employees","/rules","/history"):
        assert http.get(path).status_code==200
    def post(path,**data):
        response=http.post(path,data=dict(data,csrf=csrf))
        assert response.status_code==200
        return response.text
    assert "ZMM220" in post("/devices/test",id="2")
    assert "فرق الساعة 0" in post("/devices/clock",id="2")
    assert "المختبر" in post("/devices/save",name="المختبر",ip="192.0.2.21",port="4370",
                              key="0",model="ZKTeco iFace950 Plus",branch="العلوم",active="1")
    assert "المختبر" not in post("/devices/delete",id="3")
    assert "وردية ثانية" in post("/manage/shift",name="وردية ثانية",start="10:00",end="17:30",grace=10)
    assert "اسم يدوي" in post("/manage/employee",code="1001",edit=1,name="اسم يدوي",department="دعم",
                             shift=1,home=1,active=1,since="2025-01-01")
    assert "عطلة رسمية" in post("/manage/holiday",day="2026-12-16",name="عطلة رسمية")
    post("/manage/holiday",day="2026-12-16",delete=1)
    day = cfg.now().date()
    start = day-timedelta(days=14)
    params = dict(employee="1001",start=str(start),end=str(day),department="دعم",device=1)
    report = http.get("/report.xlsx",params=params)
    assert report.status_code==200
    detail,summary=load_workbook(BytesIO(report.content)).worksheets
    assert summary.max_row==2 and detail.max_row==16
    assert detail["C2"].value=="اسم يدوي"
    assert http.get("/raw",params=dict(employee="1001",day=str(day))).status_code==200
    assert http.get("/",params=dict(start="2026-12-16",end="2026-10-01")).status_code==400
    post("/logout")
    assert http.get("/report.xlsx",follow_redirects=False).status_code==303

def test_idempotent_and_isolation(http):
    with Session.begin() as s:
        assert s.scalar(text("PRAGMA journal_mode"))=="wal"
        original = s.scalar(select(func.count()).select_from(Punch))
        assert original>0
        assert s.scalar(select(func.count()).select_from(Employee))==12
        assert s.get(Roster,(1,"1001")).privilege==14
        s.get(Device,1).ip="192.0.2.254"
    assert sync.run()
    with Session() as s:
        results = list(s.scalars(select(History).order_by(History.id.desc()).limit(2)))
        assert results[0].state=="ok" and results[0].inserted==0
        assert "TimeoutError" in results[1].error
        assert s.scalar(select(func.count()).select_from(Punch))==original

def test_filtered_import_and_cross_gate_pair(http):
    day=date(2026,12,16)
    def event(t):
        return Item(user_id="009",timestamp=t,status=15,punch=0)
    with Session.begin() as s:
        for device,hour in [(1,8),(2,17)]:
            d = s.get(Device,device)
            events = [event(datetime(2026,12,16,hour)),event(datetime(2026,12,17,16))]
            assert sync.ingest(s,d,terminals.Buffer([],events,d.serial),day,day)==(1,1)
        result = list(rows(s,Filters(day,day,employee="009",device=1)))
        assert len(result)==1 and result[0]["seconds"]==9*3600
        assert result[0]["methods"]==["face"]
        s.add(Holiday(day=day,name="عطلة"))
        assert next(rows(s,Filters(day,day,employee="009")))["flags"]==["holiday"]

def test_batch_50000(http):
    base = datetime(2025,1,1)
    payload = [dict(device_id=1,employee_code="1001",punch_time=base+timedelta(seconds=i),
               method="face",status=15,punch=0,uid="1",verify_mode=None) for i in range(50000)]
    for expected in (50000,0):
        start = perf_counter()
        with Session.begin() as s:
            assert sync.insert_events(s,payload)==expected
        print(f"SQLite insert+commit 50000 rows ({expected} new): {(perf_counter()-start)*1000:.1f} ms")

def test_manual_background_and_gate(http):
    csrf = sign_in(http)
    payload = {"csrf":csrf,"start":"2026-12-16","end":"2026-12-16","device":"1"}
    assert http.post("/sync",data=payload,follow_redirects=False).status_code==303
    assert sync.gate.acquire(timeout=15)
    try:
        assert not sync.run("scheduled")
        with Session() as s:
            last=s.scalar(select(History).order_by(History.id.desc()).limit(1))
            assert last.source=="manual" and last.state=="ok"
            assert last.device_id==1 and last.inserted==0
    finally:
        sync.gate.release()

def test_duplicate_preserved_for_audit(http):
    with Session.begin() as s:
        d=s.get(Device,1)
        t=datetime(2026,12,16,8,30)
        data=[Item(user_id="009",timestamp=t+timedelta(seconds=x),status=1,punch=0)
              for x in [0,0,45]]
        assert sync.ingest(s,d,terminals.Buffer([],data,d.serial))==(3,2)
        r=next(rows(s,Filters(t.date(),t.date(),employee="009")))
        assert r["count"]==2 and r["last"] is None
