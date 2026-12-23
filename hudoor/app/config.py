import os
from datetime import datetime, time
from ipaddress import ip_network, IPv4Address
from pathlib import Path
from zoneinfo import ZoneInfo

from cryptography.fernet import Fernet
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
PROFILE = Path(os.environ.get("HUDOOR_PROFILE") or ROOT).resolve()
load_dotenv(PROFILE / ".env", encoding="utf-8-sig")

def flag(name, default):
    value = os.getenv(name, default).lower()
    if value not in ("true", "false"):
        raise ValueError(f"Invalid boolean {name}")
    return value == "true"

MOCK = flag("MOCK_MODE", "false")
DESKTOP = flag("HUDOOR_DESKTOP", "false")
RECOVERED = DESKTOP and flag("HUDOOR_RECOVERED", "false")
if DESKTOP and MOCK:
    raise RuntimeError("The Windows live launcher cannot run in demo mode.")
TERMINAL_IP = os.getenv("HUDOOR_TERMINAL_IP", "").strip()
TERMINAL_PORT = 4370
TZ = ZoneInfo(os.getenv("TZ", "Asia/Baghdad"))
CLOCK = time.fromisoformat(os.getenv("SYNC_TIME", "17:30"))
if len(os.getenv("SYNC_TIME","17:30")) != 5 or CLOCK.second or CLOCK.microsecond or CLOCK.tzinfo:
    raise ValueError("Use local HH:MM for SYNC_TIME")
SCHEDULER = flag("SCHEDULER", "true")
DEBOUNCE = int(os.getenv("DEBOUNCE_MINUTES", "2"))
WEEKEND = {int(i) for i in os.getenv("WEEKEND","4,5").split(",") if i.strip()}
POLICY = os.getenv("DELAY_POLICY", "full")
SOURCE = os.getenv("VERIFY_SOURCE", "status")
VERIFY = {int(k): v for k,v in (p.split(":") for p in os.getenv(
    "VERIFY_CODES","15:face,1:finger,4:card,3:pin,0:pin").split(","))}
LABELS = {"face":"وجه", "finger":"بصمة", "card":"بطاقة", "pin":"رمز", "unknown":"غير معروف"}
if not (0 <= DEBOUNCE <= 60 and WEEKEND <= set(range(7)) and
        POLICY in ("full","after_grace") and SOURCE in ("status","punch") and
        set(VERIFY.values()) <= LABELS.keys()):
    raise ValueError("Invalid attendance configuration")
NETWORKS = tuple(ip_network(n.strip()) for n in os.getenv(
    "ALLOW_NETWORKS","10.0.0.0/8,172.16.0.0/12,192.168.0.0/16").split(","))
if DESKTOP and TERMINAL_IP:
    endpoint = IPv4Address(TERMINAL_IP)
    if (endpoint.is_loopback or endpoint.is_multicast or endpoint.is_link_local or
            endpoint.is_unspecified or not any(endpoint in n for n in NETWORKS)):
        raise ValueError("HUDOOR_TERMINAL_IP must be an authorized device in ALLOW_NETWORKS")
    TERMINAL_IP = str(endpoint)
CDN = flag("USE_CDN", "false")
SECURE = flag("COOKIE_SECURE", "false")
HOSTS = [h.strip() for h in os.getenv("ALLOWED_HOSTS","localhost,127.0.0.1").split(",")]
KEY = os.getenv("SECRET_KEY","")
ADMIN = os.getenv("ADMIN_HASH","")
if len(KEY) != 44 or len(ADMIN.split(".")[-1]) != 64 or ADMIN.count(".") != 1:
    raise RuntimeError("Run python configure.py --mock or --live before starting")
CIPHER = Fernet(KEY.encode())
MODE = "mock" if MOCK else "live"
DATA = PROFILE / "data"
if not os.getenv("DATABASE_URL"):
    DATA.mkdir(exist_ok=True)
URL = os.getenv("DATABASE_URL") or f"sqlite:///{(DATA / (MODE+'.sqlite3')).as_posix()}"

def now():
    """Terminal wall clock in the site's timezone, matching pyzk's naive timestamps."""
    return datetime.now(TZ).replace(tzinfo=None, microsecond=0)
