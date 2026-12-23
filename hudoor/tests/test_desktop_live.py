"""Exercise the real-mode code path with a transport double. No LAN traffic."""
from datetime import datetime, time
from io import BytesIO
from types import SimpleNamespace as Row
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy import select, func

from app import config as cfg, main, terminals, sync
from app.db import Base, Device, Session, History, Employee, Punch, Installation, engine, bootstrap
from test_service import sign_in


@pytest.fixture
def live(monkeypatch):
    Base.metadata.drop_all(engine)
    monkeypatch.setattr(cfg, "MODE", "live")
    monkeypatch.setattr(cfg, "MOCK", False)
    monkeypatch.setattr(cfg, "DESKTOP", True)
    monkeypatch.setattr(cfg, "TERMINAL_IP", "192.0.2.50")
    monkeypatch.setitem(main.templates.env.globals, "desktop", True)
    monkeypatch.setitem(main.templates.env.globals, "mock", False)
    monkeypatch.setattr(terminals, "simulate", lambda *_: pytest.fail("No demo fallback"))
    factory = MagicMock()
    monkeypatch.setattr(terminals, "ZK", factory)
    device = factory.return_value.connect.return_value
    device.tcp = True
    device.get_serialnumber.return_value = "TEST-DESKTOP-01"
    device.get_firmware_version.return_value = "Test firmware"
    device.get_platform.return_value = "ZMM220"
    device.get_face_version.return_value = 7
    device.users, device.records = 1, 2
    device.get_time.return_value = cfg.now()
    device.get_users.return_value = [Row(user_id="00072",name="موظف الفحص",privilege=0)]
    device.get_attendance.return_value = [
        Row(user_id="00072",uid=900,status=mode,punch=n,
            timestamp=datetime.combine(cfg.now().date(),time(hour,30)))
        for n,(hour,mode) in enumerate([(8,15),(16,1)])]
    return factory,device


def test_live_first_start_and_import(live):
    factory, device = live
    with TestClient(main.app) as http:
        csrf = sign_in(http)
        page = http.get("/devices")
        assert "LIVE" in page.text and "تجريبي" not in page.text
        assert "192.0.2.50:4370" in page.text and "بانتظار الاختبار" in page.text
        assert "DEMO-" not in page.text and "192.0.2.51" not in page.text
        with Session() as s:
            assert s.get(Installation,1).mode=="live"
            assert s.scalar(select(func.count()).select_from(Employee))==0
            d=s.scalar(select(Device))
            assert d.name=="Terminal" and d.active and d.serial is None
            assert cfg.CIPHER.decrypt(d.secret.encode())==b"0"
        sync.run("scheduled")
        factory.assert_not_called()
        test=http.post('/devices/test',data={'csrf':csrf, 'id':'1'})
        assert "TEST-DESKTOP-01" in test.text and "نجح الاتصال بالجهاز" in test.text
        factory.assert_called_once_with("192.0.2.50",port=4370,password=0,
                                         timeout=20,force_udp=False,ommit_ping=True,encoding="UTF-8")
        device.disable_device.assert_not_called()
        device.get_attendance.assert_not_called()
        device.disconnect.assert_called_once()
        r=http.post('/sync',data={'csrf':csrf,'device':'1'},follow_redirects=False)
        assert r.status_code==303 and r.headers['location']=='/history'
        main.app.state.worker.submit(lambda:None).result(timeout=5)
        device.disable_device.assert_called_once()
        device.enable_device.assert_called_once()
        assert device.disconnect.call_count==2
        device.clear_attendance.assert_not_called()
        device.set_time.assert_not_called()
        with Session() as s:
            assert s.get(Employee,'00072').name=='موظف الفحص'
            assert s.scalar(select(History)).inserted==2
        sync.run("scheduled")
        with Session() as s:
            assert s.scalar(select(func.count()).select_from(Punch))==2
            assert s.scalar(select(History).order_by(History.id.desc())).inserted==0
        book=load_workbook(BytesIO(http.get('/report.xlsx').content))
        assert book.worksheets[0]["B2"].value==book.worksheets[1]["A2"].value=="00072"


def test_no_simulated_success_on_failure(live):
    factory,device=live
    factory.return_value.connect.side_effect=TimeoutError("TCP timed out")
    with TestClient(main.app) as http:
        token=sign_in(http)
        page=http.post('/devices/test',data=dict(csrf=token,id=1))
        assert 'TCP timed out' in page.text and 'نجح الاتصال بالجهاز' not in page.text
        assert 'بانتظار الاختبار' in page.text
        with Session() as s:
            assert s.get(Device,1).serial is None
            assert s.scalar(select(Employee)) is None


def test_preset_preserves_existing_live_values(live,monkeypatch):
    monkeypatch.setattr(cfg,"DESKTOP",False)
    bootstrap()
    with Session.begin() as s:
        s.add(Device(name='البوابة',ip=cfg.TERMINAL_IP,port=4370,branch='مبنى سابق',
                     active=False,serial="MY-PREVIOUS-DEVICE",secret=cfg.CIPHER.encrypt(b"42").decode()))
    monkeypatch.setattr(cfg,"DESKTOP",True)
    bootstrap()
    bootstrap()
    with Session() as s:
        d=s.scalars(select(Device)).one()
        assert d.name=='البوابة' and not d.active and d.serial=="MY-PREVIOUS-DEVICE"
        assert cfg.CIPHER.decrypt(d.secret.encode())==b"42"


def test_removed_preset_does_not_reappear(live):
    bootstrap()
    with Session.begin() as s:
        s.delete(s.get(Device,1))
    bootstrap()
    with Session() as s:
        assert s.scalar(select(Device)) is None


def test_mock_database_guard(live,monkeypatch):
    monkeypatch.setattr(cfg,"DESKTOP",False)
    monkeypatch.setattr(cfg,"MOCK",True)
    monkeypatch.setattr(cfg,"MODE","mock")
    bootstrap()
    monkeypatch.setattr(cfg,"DESKTOP",True)
    monkeypatch.setattr(cfg,"MOCK",False)
    monkeypatch.setattr(cfg,"MODE","live")
    with pytest.raises(RuntimeError,match="Mode"):
        bootstrap()
    with Session() as s:
        assert s.get(Installation,1).mode=="mock"
        assert not s.scalar(select(Device).where(Device.ip==cfg.TERMINAL_IP))


def test_unreadable_key_needs_explicit_verified_reentry(live):
    from cryptography.fernet import Fernet
    factory, device = live
    opaque = Fernet(Fernet.generate_key()).encrypt(b"199").decode()
    with TestClient(main.app) as http:
        with Session.begin() as s:
            d = s.get(Device, 1)
            d.serial, d.secret = "TEST-DESKTOP-01", opaque
        csrf = sign_in(http)
        page = http.get("/devices")
        assert "اختبار وحفظ المفتاح" in page.text and opaque not in page.text
        assert "توقفت مزامنة بعض الأجهزة" in http.get("/").text
        assert http.post("/sync", data={"csrf":csrf, "device":"1"}).url.path == "/devices"
        sync.run("scheduled")
        assert http.post("/devices/clock", data={"csrf":csrf, "id":1}).url.path == "/devices"
        for value in ("", "-1", "12b", "2147483648"):
            http.post("/devices/test", data={"csrf":csrf, "id":1, "key":value})
        http.post("/devices/save",data={"csrf":csrf,"id":1,"ip":cfg.TERMINAL_IP,"port":"4370",
                  "key":"1234","name":"Terminal","model":"iFace","branch":"test","active":"1"})
        factory.assert_not_called()
        with Session() as s:
            assert s.get(Device, 1).secret == opaque
            assert s.scalar(select(History)) is None

        params = {"csrf":csrf, "id":1, "key":"123465"}
        factory.return_value.connect.side_effect = RuntimeError("Unauthenticated 123465")
        failed = http.post("/devices/test", data=params)
        assert "رفض الجهاز" in failed.text and "123465" not in failed.text
        factory.return_value.connect.side_effect = None
        device.get_serialnumber.return_value = "OTHER"
        mismatch = http.post("/devices/test", data=params)
        assert "الرقم التسلسلي مختلف" in mismatch.text
        with Session() as s:
            d = s.get(Device,1)
            assert d.secret == opaque and d.serial == "TEST-DESKTOP-01"
        device.get_serialnumber.return_value = "TEST-DESKTOP-01"
        test = http.post("/devices/test", data=params)
        assert "نجح الاتصال بالجهاز" in test.text and "اختبار وحفظ المفتاح" not in test.text
        assert "123465" not in test.text and factory.call_args.kwargs["password"] == 123465
        with Session() as s:
            assert cfg.CIPHER.decrypt(s.get(Device,1).secret.encode()) == b"123465"
        device.get_attendance.assert_not_called()
        device.set_time.assert_not_called()
        device.clear_attendance.assert_not_called()
        sync.run("scheduled")
        device.get_attendance.assert_called_once()


def test_locked_device_does_not_block_healthy_terminal(live):
    factory, device = live
    bootstrap()
    with Session.begin() as s:
        d = s.get(Device, 1)
        d.serial = "TEST-DESKTOP-01"
        s.add(Device(name="Other",ip="192.0.2.20",branch="Test",active=True,
                     secret="damaged",serial="OTHER"))
    sync.run("scheduled")
    factory.assert_called_once()
    assert factory.call_args.args[0] == cfg.TERMINAL_IP
    with Session() as s:
        assert [(h.device_id,h.state) for h in s.scalars(select(History))] == [(1,"ok")]


def test_fresh_desktop_waits_for_manual_registration(live, monkeypatch):
    factory, device = live
    monkeypatch.setattr(cfg, "TERMINAL_IP", "")
    with TestClient(main.app) as http:
        csrf = sign_in(http)
        with Session() as s:
            assert s.scalar(select(Device)) is None
        sync.run("scheduled")
        factory.assert_not_called()
        result = http.post("/devices/save", data={
            "csrf": csrf, "name": "Test terminal", "ip": "192.0.2.50",
            "port": "4370", "model": "iFace950 Plus", "branch": "Test", "active": "1", "key": "0"})
        assert result.status_code == 200
        with Session() as s:
            assert s.scalars(select(Device)).one().ip == "192.0.2.50"
        sync.run("scheduled")
        factory.assert_not_called()
