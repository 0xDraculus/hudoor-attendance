"""Run with the existing conftest.py, which creates its own mock SQLite database."""
from datetime import datetime, time
from io import BytesIO
from pathlib import Path
import re

from openpyxl import load_workbook

from app import config as cfg
from app.db import Session, Punch
from test_service import sign_in


def test_public_employee_code_matches_both_sheets(http):
    csrf = sign_in(http)
    day = cfg.now().date()
    code = "00072"
    staff = http.post("/manage/employee", data={
        "csrf": csrf, "code": code, "name": "موظف تجريبي", "department": "المكتبة",
        "shift": "1", "home": "1", "active": "1", "since": str(day)})
    with Session.begin() as db:
        db.add(Punch(device_id=1, employee_code=code, punch_time=datetime.combine(day, time(8, 15)),
                     uid="9876", method="face", status=15, verify_mode=15, punch=0))
    params = {"employee": code, "day": str(day)}
    dashboard = http.get("/", params={"employee": code, "start": str(day), "end": str(day)})
    raw = http.get("/raw", params=params)
    pattern = '<bdi class="employee-id" dir="ltr">00072</bdi>'
    for response in (dashboard, staff, raw):
        assert response.status_code == 200
        assert pattern in response.text
    assert "9876" in raw.text
    assert 'data-code="00072"' in dashboard.text
    assert "رقم الموظف" in dashboard.text
    book = load_workbook(BytesIO(http.get("/report.xlsx", params={"employee": code}).content))
    assert book.sheetnames == ["التفاصيل اليومية", "ملخص الفترة"]
    for sheet, cell in zip(book.worksheets, ("B2", "A2")):
        assert sheet.sheet_view.rightToLeft and sheet.max_row == 2
        assert sheet[cell].value == code and sheet[cell].data_type == "s"


def test_local_ui_assets_and_landmarks(http):
    sign_in(http)
    for path in ("/", "/login", "/employees", "/devices", "/rules", "/history"):
        doc = http.get(path).text
        assert 'lang="ar" dir="rtl"' in doc
        assert all("<" + tag in doc for tag in ["header", "main", "footer"])
        assert path == "/login" or '<nav id="nav"' in doc
        assert 'data-theme-toggle' in doc and 'https://cdn.' not in doc
        assert {"fonts.css", "tokens.css", "style.css", "theme.js", "ui.js"}.issubset(
            set(re.findall(r'"/static/([^"]+)"', doc)))
    for name in ("fonts.css", "tokens.css", "style.css", "theme.js", "ui.js"):
        assert http.get("/static/" + name).status_code == 200
    html = http.get("/?department=empty-zz").text
    assert 'id="empty" class="empty" >' in html and 'data-reset' in html


def test_colour_and_spacing_token_references():
    folder = Path(__file__).resolve().parents[1] / "app" / "static"
    style = (folder / "style.css").read_text(encoding="utf-8")
    tokens = (folder / "tokens.css").read_text(encoding="utf-8")
    assert '[data-theme="dark"]' in tokens
    assert ":focus-visible" in style and "prefers-reduced-motion" in style
    assert not re.search(r"#[0-9a-fA-F]{6}\b", style)
    assert set(re.findall(r"var\((--[\w-]+)", style)) <= set(
        re.findall(r"(--[\w-]+)\s*:", tokens + style))
