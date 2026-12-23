from collections import defaultdict
from io import BytesIO
import re
import json
from tempfile import SpooledTemporaryFile
from datetime import date,time
from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Font, PatternFill, Alignment
from openpyxl.utils import get_column_letter
from .config import LABELS
from .report import STATES

DAILY = ["التاريخ","رمز الموظف","الاسم","القسم","الفرع","الحضور","الانصراف","طريقة التحقق",
         "ساعات العمل","التأخير بالدقائق","الخروج المبكر بالدقائق","الحالة"]
SUMMARY = ["رمز الموظف","الاسم","القسم","أيام العمل","أيام الحضور","أيام التأخير","أيام الغياب",
           "دقائق التأخير","دقائق الخروج المبكر","مجموع الساعات","بصمات ناقصة","أيام معلّقة"]

def workbook(records):
    # Determine widths and summaries before writing the first XML row. Spill to
    # temporary storage on large exports instead of retaining millions of cells.
    with SpooledTemporaryFile(max_size=4*1024*1024,mode="w+t",encoding="utf-8") as spool:
        return build(records,spool)

def build(records,spool):
    totals = defaultdict(lambda:[0]*9)
    def measure(widths,fields):
        for i,v in enumerate(fields):
            size = len(v) if isinstance(v,str) else 11
            widths[i] = min(68,max(widths[i],size*1.35+4))
    widths = [12]*len(DAILY)
    measure(widths,DAILY)
    count = 0
    for r in records:
        count += 1
        if count >= 1048576:
            raise ValueError("تجاوز التقرير سعة Excel. اختر فترة أقصر أو قسماً واحداً")
        e = r["employee"]
        flags = r["flags"]
        label = "، ".join(STATES[x] for x in flags)
        if r["holiday"]:
            label += " · "+r["holiday"]
        fields = [r["day"].isoformat(),e.code,e.name,e.department,r["branch"],
                  r["first"].time().isoformat() if r["first"] else None,
                  r["last"].time().isoformat() if r["last"] else None,
                  "، ".join(LABELS[m] for m in r["methods"]),
                  r["seconds"]/86400,r["delay"],r["early"],label]
        measure(widths,fields)
        spool.write(json.dumps(fields,ensure_ascii=False)+"\n")
        key = e.code,e.name,e.department
        values = (r["workday"],r["attended"],"late" in flags,"absent" in flags,
                  r["delay"],r["early"],r["seconds"],"missing" in flags,
                  "open" in flags or "pending" in flags)
        for i,v in enumerate(values):
            totals[key][i] += v
    sw = [12]*len(SUMMARY)
    measure(sw,SUMMARY)
    for key,v in totals.items():
        v[6] /= 86400
        measure(sw, [*key,*v])
    book = Workbook(write_only=True)
    header = PatternFill("solid",fgColor="13354B")
    stripe = PatternFill("solid",fgColor="EEF7F6")
    titlefont = Font(name="Arial",bold=True,color="FFFFFF",size=12)
    normal = Font(name="Arial",color="173B4E",size=11)
    align = Alignment(horizontal="center",vertical="center",readingOrder=2)
    def append(sheet,number,values,formats):
        out = []
        for i,v in enumerate(values,1):
            if isinstance(v,str):
                v = re.sub(r"[\x00-\x08\x0b-\x0c\x0e-\x1f]","",v)
            cell = WriteOnlyCell(sheet,value=v)
            if isinstance(v,str):
                cell.data_type = "s"
            cell.font = titlefont if number==1 else normal
            if number==1:
                cell.fill = header
            elif number%2==0:
                cell.fill = stripe
            if i in formats:
                cell.number_format = formats[i]
            cell.alignment = align
            out.append(cell)
        sheet.append(out)
    def prepare(name,head,sizes,n):
        sheet = book.create_sheet(name)
        sheet.sheet_view.rightToLeft = True
        sheet.freeze_panes = "C2"
        sheet.auto_filter.ref = f"A1:{get_column_letter(len(head))}{n+1}"
        sheet.sheet_view.showGridLines = False
        sheet.sheet_properties.pageSetUpPr.fitToPage = True
        sheet.page_setup.orientation = "landscape"
        sheet.page_setup.fitToWidth = 1
        sheet.page_setup.fitToHeight = 0
        sheet.print_title_rows = "1:1"
        sheet.sheet_format.defaultRowHeight = 21
        sheet.row_dimensions[1].height = 32
        for index,w in enumerate(sizes,1):
            sheet.column_dimensions[get_column_letter(index)].width = w
        append(sheet,1,head,{})
        return sheet
    detail = prepare("التفاصيل اليومية",DAILY,widths,count)
    spool.seek(0)
    for number,line in enumerate(spool,2):
        fields = json.loads(line)
        fields[0] = date.fromisoformat(fields[0])
        for pos in (5,6):
            if fields[pos]:
                fields[pos] = time.fromisoformat(fields[pos])
        append(detail,number,fields,{1:"yyyy-mm-dd",6:"hh:mm:ss",7:"hh:mm:ss",9:"[h]:mm:ss"})
    summary = prepare("ملخص الفترة",SUMMARY,sw,len(totals))
    for number,(key,v) in enumerate(sorted(totals.items()),2):
        append(summary,number,[*key,*v],{10:"[h]:mm:ss"})
    stream = BytesIO()
    book.save(stream)
    return stream.getvalue()
