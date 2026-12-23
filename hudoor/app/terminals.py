"""The only module that talks to a terminal. It never downloads biometric templates."""
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from ipaddress import IPv4Address
from types import SimpleNamespace as Item
import socket

from zk import ZK
from . import config as cfg

NAMES = ("نور علي حسن","حيدر محمد كريم","سارة عبد الله","علي ناصر أحمد",
         "زينب قاسم سالم","عمر ياسر جاسم","رنا عامر عباس","عباس مهدي صالح",
         "مريم سعد محمود","أحمد حسن رشيد","بتول ناظم فاضل","يوسف كريم طه")

@dataclass
class Buffer:
    users: list
    events: list
    serial: str

def address(ip):
    ip = IPv4Address(ip)
    if not cfg.MOCK and (ip.is_loopback or ip.is_multicast or ip.is_link_local or
                         ip.is_unspecified or not any(ip in n for n in cfg.NETWORKS)):
        raise ValueError("عنوان الجهاز خارج الشبكات المسموحة")
    return str(ip)

def client(d):
    address(d.ip)
    z = ZK(d.ip, port=d.port, password=int(cfg.CIPHER.decrypt(d.secret.encode())),
           timeout=20, force_udp=False, ommit_ping=True, encoding="UTF-8")
    # force_udp=False alone can still allow fallback in some pyzk builds.
    def tcp_only():
        with socket.create_connection((d.ip,d.port),timeout=20):
            return 0
    z.helper.test_tcp = tcp_only
    return z

def describe(exc):
    if isinstance(exc,ExceptionGroup):
        return " | ".join(describe(e) for e in exc.exceptions)
    return f"{type(exc).__name__}: {exc}"

@contextmanager
def connection(d, freeze=False):
    z = client(d)
    conn = None
    attempt = False
    problems = []
    try:
        conn = z.connect()
        if not getattr(conn,"tcp",False):
            raise ConnectionError("Expected TCP transport")
        if freeze:
            attempt = True
            if conn.disable_device() is False:
                raise RuntimeError("disable_device returned false")
        yield conn
    except Exception as exc:
        problems.append(exc)
    finally:
        if conn is not None:
            try:
                if attempt and conn.enable_device() is False:
                    raise RuntimeError("enable_device returned false")
            except Exception as exc:
                problems.append(RuntimeError("enable_device: " + describe(exc)))
            finally:
                try:
                    if conn.disconnect() is False:
                        raise RuntimeError("disconnect returned false")
                except Exception as exc:
                    problems.append(RuntimeError("disconnect: " + describe(exc)))
        else:
            sock = getattr(z, "_ZK__sock", None)
            if sock is not None:
                sock.close()
    if len(problems) == 1:
        raise problems[0]
    if problems:
        raise ExceptionGroup("Terminal operation and cleanup",problems)

def serial_number(conn,d):
    sn = str(conn.get_serialnumber() or "").strip().strip("\0").strip()
    if not sn:
        raise RuntimeError("Empty serial number")
    if d.serial and sn != d.serial:
        raise RuntimeError(f"Serial mismatch: expected {d.serial}, got {sn}")
    return sn

def simulate(d):
    if d.ip == "192.0.2.254":
        raise TimeoutError("Simulated TCP timeout")
    index = 0 if d.ip.endswith(".10") else 1
    users, events = [], []
    today = cfg.now().date()
    for i in range(index,len(NAMES),2):
        code = str(1001+i)
        users.append(Item(user_id=code,name=NAMES[i],privilege=14 if i==0 else 0))
        for delta in range(30):
            day = today - timedelta(days=delta)
            case = (i+day.toordinal()) % 8
            if day.weekday() in cfg.WEEKEND or case == 5:
                continue
            start = datetime.combine(day,time(8,30)) + timedelta(
                minutes=32 if case in (1,6) else i%10-4)
            end = datetime.combine(day,time(16,30)) + timedelta(
                minutes=-27 if case in (2,6) else i%8)
            mode = (15,1,4,15,1,3)[i%6]
            times = [(start,0,mode)]
            if case == 4:
                times.append((start+timedelta(seconds=38),0,mode))
            if case != 3:
                times.append((end,1,15 if i%2 else 1))
            events.extend(Item(user_id=code,uid=i+1,timestamp=at,status=m,
                               verify_mode=m,punch=p) for at,p,m in times)
    return Buffer(users,events,"DEMO-"+str(d.id))

def read(d):
    if cfg.MOCK:
        return simulate(d)
    with connection(d,freeze=True) as conn:
        serial = serial_number(conn,d)
        users = conn.get_users()
        events = conn.get_attendance()
        if not isinstance(users,(list,tuple)) or not isinstance(events,(list,tuple)):
            raise IOError("Invalid terminal buffer")
        if conn.read_sizes() is not False:
            expected = getattr(conn,"records",0)
            if expected and expected > len(events):
                raise IOError(f"Incomplete buffer: {len(events)} of {expected}")
        return Buffer(users,events,serial)

def inspect_device(d,adjust=False):
    info = {}
    warnings = []
    if cfg.MOCK:
        buf = simulate(d)
        info.update(serial=buf.serial, firmware="MOCK 1.0", platform="ZMM220",
                    face="MOCK 7.0",users=len(buf.users),logs=len(buf.events))
        if adjust:
            d.offset = 0
        clock = cfg.now() + timedelta(seconds=d.offset)
    else:
        with connection(d) as conn:
            info["serial"] = serial_number(conn,d)
            if adjust:
                if not d.serial:
                    raise ValueError("اختبر الاتصال أولاً لتثبيت الرقم التسلسلي")
                if conn.set_time(cfg.now()) is False:
                    raise IOError("set_time returned false")
            for label,attr in (("firmware","get_firmware_version"),
                               ("platform","get_platform"),("face","get_face_version")):
                try:
                    info[label] = getattr(conn,attr)() or "—"
                except Exception as exc:
                    warnings.append(attr + ": " + describe(exc))
                    info[label] = "—"
            try:
                if conn.read_sizes() is False:
                    raise IOError("read_sizes returned false")
                info.update(users=conn.users,logs=conn.records)
            except Exception as exc:
                info.update(users="—",logs="—")
                warnings.append(describe(exc))
            clock = conn.get_time()
    server = cfg.now()
    if not isinstance(clock,datetime):
        raise IOError("Invalid terminal clock")
    seconds = round((clock-server).total_seconds())
    return dict(info,server=server,clock=clock,seconds=seconds,drift=abs(seconds)>60,
                warnings=warnings)
