"""Never connect tests to the operator's .env database or a physical terminal."""
import hashlib
import os
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

sandbox = TemporaryDirectory(prefix="hudoor-tests-")
digest = hashlib.pbkdf2_hmac("sha256", b"sample-for-tests", b"salt", 650000).hex()
os.environ.update(MOCK_MODE="true",HUDOOR_DESKTOP="false",HUDOOR_TERMINAL_IP="",ALLOW_NETWORKS="10.0.0.0/8,192.0.2.0/24",HUDOOR_PROFILE="",TZ="Asia/Baghdad",SCHEDULER="false",
    SECRET_KEY=Fernet.generate_key().decode(),ADMIN_HASH="salt."+digest,
    COOKIE_SECURE="false",USE_CDN="false",ALLOWED_HOSTS="testserver,localhost,127.0.0.1",
    DATABASE_URL="sqlite:///"+(Path(sandbox.name)/"tests.sqlite3").as_posix(),
    WEEKEND="4,5",DEBOUNCE_MINUTES="2",DELAY_POLICY="full",VERIFY_SOURCE="status",
    VERIFY_CODES="15:face,1:finger,4:card,3:pin,0:pin",SYNC_TIME="17:30")

from app.main import app
from app.db import Base, engine

@pytest.fixture
def http():
    Base.metadata.drop_all(engine)
    with TestClient(app) as client:
        yield client
