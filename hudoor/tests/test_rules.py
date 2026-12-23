from datetime import date,datetime,time,timedelta
from types import SimpleNamespace as Item
from io import BytesIO
from openpyxl import load_workbook
import pytest

from app.report import classify,accepted,Filters
from app.excel import workbook

day = date(2026,12,16)
shift = Item(start=time(8,30),end=time(16,30),grace=15)
end = datetime.combine(day,time(18))
def punches(*values):
    return [Item(punch_time=datetime.combine(day,time.fromisoformat(v)),method="face") for v in values]

@pytest.mark.parametrize("times,flags,delay,early",[
    ([],["absent"],0,0),
    (["08:30"],["missing"],0,0),
    (["08:45","16:30"],["present"],0,0),
    (["08:45:01","16:30"],["late"],16,0),
    (["08:50","16:10"],["late","early"],20,20),
    (["09:10"],["late","missing"],40,0),
    (["08:00","13:20","16:29:59"],["early"],0,1),
    (["08:20","08:22"],["missing"],0,0)])
def test_day(times,flags,delay,early):
    r = classify(day,shift,punches(*times),False,end)
    assert (r["flags"],r["delay"],r["early"]) == (flags,delay,early)

def test_grace_policy():
    assert classify(day,shift,punches("08:50","16:30"),False,end,policy="after_grace")["delay"]==5

def test_open_day():
    noon = end.replace(hour=12)
    assert classify(day,shift,[],False,noon)["flags"]==["pending"]
    assert classify(day,shift,punches("08:30"),False,noon)["flags"]==["open"]

def test_debounce_uses_last_accepted():
    a = punches("08:30","08:32","08:32:01","08:33","16:30")
    assert [k for _,k in accepted(a,2)]==[True,False,True,False,True]
    assert len(a)==5

def test_non_working_day():
    r = classify(day,shift,punches("10:00","11:00"),True,end)
    assert r["flags"]==["holiday"] and not r["workday"] and not r["attended"]
    assert r["seconds"]==3600 and not r["early"] and not r["delay"]

def test_bad_interval():
    with pytest.raises(ValueError):
        Filters(day,day-timedelta(days=1))

def test_excel_literal_and_totals():
    emp = Item(code="0001",name="=1+1",department="المكتبة")
    data = classify(day,shift,punches("08:30","16:30"),False,end)
    records = [dict(data,employee=emp,day=day+timedelta(days=i),holiday="",branch="الرئيسي") for i in range(4)]
    book = load_workbook(BytesIO(workbook(records)))
    assert book.sheetnames==["التفاصيل اليومية","ملخص الفترة"]
    assert all(sheet.sheet_view.rightToLeft for sheet in book)
    detail,summary = book.worksheets
    assert detail["B2"].value=="0001" and detail["C2"].data_type=="s"
    assert summary["J2"].value==timedelta(hours=32)
    assert summary["D2"].value==summary["E2"].value==4
