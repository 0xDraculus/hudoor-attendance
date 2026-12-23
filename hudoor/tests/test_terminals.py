from datetime import datetime,timedelta
from types import SimpleNamespace as Item
from unittest.mock import MagicMock
import pytest
from app import config as cfg, terminals as zk

@pytest.fixture
def stub(monkeypatch):
    d = Item(ip="10.0.0.51",port=4370,serial="S1",secret=cfg.CIPHER.encrypt(b"0").decode())
    monkeypatch.setattr(cfg,"MOCK",False)
    factory = MagicMock()
    monkeypatch.setattr(zk,"ZK",factory)
    c = factory.return_value.connect.return_value
    c.tcp = True
    c.get_serialnumber.return_value="S1"
    c.get_users.return_value=[]
    c.get_attendance.return_value=[]
    c.records,c.users=0,7
    return d,factory,c

def test_options_and_cleanup(stub):
    d,z,c=stub
    buf = zk.read(d)
    assert buf.serial=="S1"
    z.assert_called_once_with(d.ip,port=4370,password=0,timeout=20,force_udp=False,
                              ommit_ping=True,encoding="UTF-8")
    assert [m[0] for m in c.method_calls]==[
        "disable_device","get_serialnumber","get_users","get_attendance",
        "read_sizes","enable_device","disconnect"]
    c.clear_attendance.assert_not_called()

@pytest.mark.parametrize("operation",["disable_device","get_serialnumber","get_users","get_attendance","read_sizes"])
def test_terminal_error(stub,operation):
    d,z,c=stub
    getattr(c,operation).side_effect=TimeoutError(operation)
    with pytest.raises(TimeoutError):
        zk.read(d)
    c.enable_device.assert_called_once()
    c.disconnect.assert_called_once()

def test_both_failures_visible(stub):
    d,z,c=stub
    c.get_attendance.side_effect=TimeoutError("read timeout")
    c.enable_device.side_effect=OSError("link lost")
    with pytest.raises(ExceptionGroup) as exc:
        zk.read(d)
    assert "read timeout" in zk.describe(exc.value) and "link lost" in zk.describe(exc.value)
    c.disconnect.assert_called_once()

def test_tcp_only(stub,monkeypatch):
    d,z,c=stub
    def unavailable(*args,**kwargs):
        raise TimeoutError()
    monkeypatch.setattr(zk.socket,"create_connection",unavailable)
    with pytest.raises(TimeoutError):
        zk.client(d).helper.test_tcp()
    c.tcp=False
    with pytest.raises(ConnectionError):
        zk.read(d)
    c.disable_device.assert_not_called()
    c.disconnect.assert_called_once()

@pytest.mark.parametrize("seconds,flag",[(60,False),(61,True),(-62,True)])
def test_probe(stub,monkeypatch,seconds,flag):
    d,z,c=stub
    now = datetime(2026,12,16,12)
    monkeypatch.setattr(cfg,"now",lambda:now)
    c.get_time.return_value=now+timedelta(seconds=seconds)
    c.get_platform.return_value="ZMM220"
    c.get_face_version.side_effect=ValueError("unsupported")
    info=zk.inspect_device(d)
    assert info["drift"] is flag and info["platform"]=="ZMM220"
    assert info["users"]==7 and info["warnings"]
    c.set_time.assert_not_called()

def test_clock_and_identity(stub):
    d,z,c=stub
    c.get_time.return_value=cfg.now()
    zk.inspect_device(d,True)
    c.set_time.assert_called_once()
    c.get_serialnumber.return_value="OTHER"
    with pytest.raises(RuntimeError):
        zk.inspect_device(d,True)
    assert c.set_time.call_count==1
