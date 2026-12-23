import hashlib
import hmac
import secrets
import threading
import time as timer
from collections import defaultdict, deque
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager, contextmanager
from datetime import date, datetime, time, timedelta
from urllib.parse import urlencode

from apscheduler.schedulers.background import BackgroundScheduler
from fastapi import FastAPI, Request, Depends, HTTPException
from fastapi.responses import RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import select, text, func
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from starlette.middleware.sessions import SessionMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware

from configure import password_hash
from . import config as cfg, sync, terminals
from .db import (Session, Device, Employee, Punch, Shift, History, Holiday, Roster,
                 bootstrap, engine)
from .excel import workbook
from .report import Filters, STATES, rows, accepted

@asynccontextmanager
async def lifespan(app):
    fresh = bootstrap()
    if cfg.MOCK and fresh:
        sync.run("demo")
    worker = ThreadPoolExecutor(max_workers=1,thread_name_prefix="manual")
    app.state.worker = worker
    scheduler = BackgroundScheduler(timezone=cfg.TZ)
    if cfg.SCHEDULER:
        scheduler.add_job(sync.run,"cron",hour=cfg.CLOCK.hour,minute=cfg.CLOCK.minute,
                          id="daily",coalesce=True,max_instances=1,misfire_grace_time=3600)
        scheduler.start()
    try:
        yield
    finally:
        if scheduler.running:
            scheduler.shutdown(wait=True)
        worker.shutdown(wait=True)
        engine.dispose()

app = FastAPI(lifespan=lifespan,docs_url=None,redoc_url=None,openapi_url=None)
app.add_middleware(SessionMiddleware,secret_key=hashlib.sha256(
    (cfg.KEY+cfg.ADMIN+cfg.MODE).encode()).hexdigest(),session_cookie="hudoor_"+cfg.MODE,
    https_only=cfg.SECURE,same_site="strict",max_age=28800)
app.add_middleware(TrustedHostMiddleware,allowed_hosts=cfg.HOSTS)
app.mount("/static",StaticFiles(directory=cfg.ROOT/"app"/"static"),name="static")
templates = Jinja2Templates(directory=cfg.ROOT/"app"/"templates")
templates.env.globals.update(mock=cfg.MOCK,cdn=cfg.CDN,timezone=str(cfg.TZ),
    schedule=cfg.CLOCK.strftime("%H:%M") if cfg.SCHEDULER else "متوقفة",
    debounce=cfg.DEBOUNCE,weekend=cfg.WEEKEND,policy=cfg.POLICY,recovered=cfg.RECOVERED,
    states=STATES,labels=cfg.LABELS,desktop=cfg.DESKTOP,default_model="ZKTeco iFace950 Plus")
templates.env.filters["clock"] = lambda t:t.strftime("%H:%M") if t else "—"

def redirect(path):
    return RedirectResponse(path,status_code=303)

def page(request,name,**context):
    return templates.TemplateResponse(request=request,name=name+".html",context={
        "csrf":request.session.setdefault("token",secrets.token_urlsafe(32)),
        "today":cfg.now().date(),"busy":sync.gate.locked(),
        "flash":request.session.pop("flash",None),**context})

@app.middleware("http")
async def headers(request,call_next):
    if request.method=="POST":
        length = request.headers.get("content-length","")
        if not length.isascii() or not length.isdecimal() or len(length)>6 or int(length)>32768:
            return Response("Invalid form size",status_code=413)
        if request.headers.get("content-type","").split(";")[0]!="application/x-www-form-urlencoded":
            return Response("Form encoding required",status_code=415)
    response = await call_next(request)
    scripts = "'self'" + (" https://cdn.jsdelivr.net 'unsafe-eval'" if cfg.CDN else "")
    response.headers.update({"Cache-Control":"no-store","X-Frame-Options":"DENY",
        "Referrer-Policy":"same-origin","X-Content-Type-Options":"nosniff",
        "Content-Security-Policy":f"default-src 'self'; script-src {scripts}; style-src 'self' 'unsafe-inline'; img-src 'self' data:; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"})
    return response

def authenticated(request:Request):
    if request.session.get("admin") is not True or request.session.get("until",0)<timer.time():
        raise HTTPException(303,headers={"Location":"/login"})

async def form_data(request:Request):
    form = await request.form()
    token = request.session.get("token","")
    if not token or not hmac.compare_digest(token.encode(),str(form.get("csrf","")).encode()):
        raise HTTPException(403,"انتهت الجلسة. أعد تحميل الصفحة")
    return form

def session():
    with Session() as s:
        yield s

auth = [Depends(authenticated)]
attempts = defaultdict(deque)
limiter = threading.Lock()

@app.get("/health")
def health():
    with Session() as s:
        s.execute(text("SELECT 1"))
    return {"status":"ok"}

@app.get("/login")
def login_page(request:Request):
    return page(request,"login")

@app.post("/login")
def login(request:Request,form=Depends(form_data)):
    ip = request.client.host if request.client else "-"
    now = timer.monotonic()
    with limiter:
        recent = attempts[ip]
        while recent and recent[0]<now-300:
            recent.popleft()
        if len(recent)>=8:
            raise HTTPException(429,"محاولات كثيرة. انتظر خمس دقائق")
        recent.append(now)
    salt,digest = cfg.ADMIN.split(".")
    if hmac.compare_digest(password_hash(form.get("password",""),salt),digest) and form.get("user")=="admin":
        request.session.clear()
        request.session.update(admin=True,until=timer.time()+28800,token=secrets.token_urlsafe(32))
        with limiter:
            attempts.pop(ip,None)
        if cfg.DESKTOP:
            with Session() as s:
                if any(d.needs_key or (d.active and not d.serial) for d in s.scalars(select(Device))):
                    return redirect("/devices")
        return redirect("/")
    return page(request,"login",error="اسم المستخدم أو كلمة المرور غير صحيحة")

@app.post("/logout",dependencies=auth)
def logout(request:Request,form=Depends(form_data)):
    request.session.clear()
    return redirect("/login")

def day_value(value):
    if value:
        day = date.fromisoformat(value)
        if not 2000<=day.year<=2099:
            raise ValueError("التاريخ خارج المجال")
        return day
    return None

def filters(request:Request):
    p = request.query_params
    today = cfg.now().date()
    try:
        return Filters(day_value(p.get("start")) or today,day_value(p.get("end")) or today,
            p.get("branch",""),int(p.get("device") or "0"),p.get("employee",""),
            p.get("department",""),p.get("state",""))
    except ValueError as e:
        raise HTTPException(400,"تحقق من التواريخ والفلاتر. الحد الأقصى 366 يوماً") from e

def options(s):
    devices = list(s.scalars(select(Device).order_by(Device.name)))
    employees = list(s.scalars(select(Employee).order_by(Employee.name)))
    return dict(devices=devices,employees=employees,branches=sorted({d.branch for d in devices}),
        departments=sorted({e.department for e in employees}),
        shifts=list(s.scalars(select(Shift).order_by(Shift.id))))

@app.get("/",dependencies=auth)
def dashboard(request:Request,p:int=1,f=Depends(filters),s=Depends(session)):
    today = cfg.now().date()
    kpi = dict(total=0,present=0,late=0,missing=0,absent=0)
    for r in rows(s,Filters(today,today)):
        kpi["total"] += 1
        kpi["present"] += r["attended"]
        for key in ("late","missing","absent"):
            kpi[key] += key in r["flags"]
    last = s.scalar(select(History).where(History.state=="ok").order_by(History.id.desc()).limit(1))
    latest = select(func.max(History.id)).join(Device,Device.id==History.device_id).where(
        Device.active.is_(True)).group_by(History.device_id)
    failed = s.scalar(select(History).where(History.id.in_(latest),History.state=="error")
                      .order_by(History.id.desc()).limit(1))
    p = max(1,p)
    records = []
    count = 0
    for count,r in enumerate(rows(s,f),1):
        if (p-1)*50<count<=p*50:
            records.append(r)
    return page(request,"dashboard",kpi=kpi,last=last,failed=failed,
                records=records,total=count,number=p,q=urlencode(vars(f)),f=f,**options(s))

@app.get("/report.xlsx",dependencies=auth)
def export(f=Depends(filters),s=Depends(session)):
    try:
        data = workbook(rows(s,f))
    except ValueError as e:
        raise HTTPException(400,str(e)) from e
    return Response(data,media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition":f'attachment; filename="Hudoor_{f.start}_{f.end}.xlsx"'})

@app.get("/raw",dependencies=auth)
def raw(request:Request,employee:str,day:date,s=Depends(session)):
    e = s.get(Employee,employee)
    if not e:
        raise HTTPException(404)
    if not 2000<=day.year<=2099:
        raise HTTPException(400,"تحقق من التاريخ")
    midnight = datetime.combine(day,time.min)
    punches = list(s.scalars(select(Punch).where(Punch.employee_code==employee,
        Punch.punch_time>=midnight,Punch.punch_time<midnight+timedelta(days=1))
        .order_by(Punch.punch_time,Punch.id)))
    return page(request,"raw",employee=e,day=day,items=list(accepted(punches,cfg.DEBOUNCE)),
                devices={d.id:d for d in s.scalars(select(Device))})

@app.get("/history",dependencies=auth)
def history(request:Request,p:int=1,s=Depends(session)):
    p = max(p,1)
    items = list(s.scalars(select(History).order_by(History.id.desc()).offset((p-1)*50).limit(51)))
    return page(request,"history",items=items[:50],more=len(items)>50,number=p)

@app.post("/sync",dependencies=auth)
def manual(request:Request,form=Depends(form_data)):
    try:
        lo,hi = day_value(form.get("start")),day_value(form.get("end"))
        target = int(form.get("device") or 0)
        if lo and hi and hi<lo:
            raise ValueError()
    except ValueError:
        raise HTTPException(400,"تحقق من الفترة")
    with Session() as s:
        query = select(Device).where(Device.active.is_(True))
        if target:
            query = query.where(Device.id==target)
        targets = s.scalars(query).all()
        if not targets:
            request.session["flash"] = "لا يوجد جهاز نشط للمزامنة"
            return redirect("/devices")
        locked_count = sum(d.needs_key for d in targets)
        if locked_count == len(targets):
            request.session["flash"] = "أدخل مفتاح الاتصال واختبره أولاً، أو اختر جهازاً جاهزاً للمزامنة."
            return redirect("/devices")
    if not sync.gate.acquire(False):
        request.session["flash"] = "توجد عملية على الأجهزة الآن. أعد المحاولة لاحقاً"
    else:
        try:
            request.app.state.worker.submit(sync.run,"manual",lo,hi,target,True)
        except Exception:
            sync.gate.release()
            raise
        request.session["flash"] = ("بدأت مزامنة الأجهزة الجاهزة فقط. راجع مفاتيح الاتصال في صفحة الأجهزة."
                                    if locked_count else "بدأ طلب المزامنة. حدّث السجل لمتابعة النتيجة")
    return redirect("/history")

@app.get("/devices",dependencies=auth)
def devices_page(request:Request,s=Depends(session)):
    return page(request,"devices",**options(s))

@app.get("/employees",dependencies=auth)
def employee_page(request:Request,s=Depends(session)):
    roster = defaultdict(list)
    for r,d in s.execute(select(Roster,Device).join(Device,Device.id==Roster.device_id)):
        roster[r.employee_code].append((d.name,r.privilege,r.device_name))
    return page(request,"employees",roster=roster,**options(s))

@app.get("/rules",dependencies=auth)
def rules(request:Request,s=Depends(session)):
    holidays = s.scalars(select(Holiday).order_by(Holiday.day.desc())).all()
    return page(request,"rules",holidays=holidays,**options(s))

def required(form,key,limit=100):
    val = form.get(key,"").strip()
    if not val or len(val)>limit or any(ord(c)<32 for c in val):
        raise ValueError("تحقق من القيم المطلوبة وطول الحقول")
    return val

def number(form,key,low,high):
    val = int(required(form,key,12))
    if not low<=val<=high:
        raise ValueError("قيمة رقمية خارج المجال")
    return val

def existing(s,kind,key):
    obj = s.get(kind,key)
    if not obj:
        raise ValueError("السجل غير موجود")
    return obj

@contextmanager
def exclusive():
    if not sync.gate.acquire(False):
        raise ValueError("هناك عملية جارية على الأجهزة. حاول بعد اكتمالها")
    try:
        yield
    finally:
        sync.gate.release()

@app.post("/devices/{action}",dependencies=auth)
def device_action(action:str,request:Request,form=Depends(form_data),s=Depends(session)):
    try:
        with exclusive():
            ident = int(form.get("id") or 0)
            d = existing(s,Device,ident) if ident else Device()
            needs_key = bool(ident and d.needs_key)
            if action=="save":
                if needs_key and form.get("key"):
                    raise ValueError("استخدم «اختبار وحفظ المفتاح» للتحقق من مفتاح الاتصال.")
                d.name = required(form,"name")
                d.model = required(form,"model")
                d.branch = required(form,"branch")
                d.ip = terminals.address(required(form,"ip"))
                d.port = number(form,"port",1,65535)
                d.active = "active" in form
                if not ident or form.get("key"):
                    key = number(form,"key",0,2147483647)
                    d.secret = cfg.CIPHER.encrypt(str(key).encode()).decode()
                s.add(d)
            elif action=="delete" and ident:
                if any(s.scalar(select(model).where(field==ident).limit(1)) is not None
                       for model,field in [(Punch,Punch.device_id),(Roster,Roster.device_id),
                                           (Employee,Employee.home_id)]):
                    raise ValueError("للجهاز سجلات مرتبطة. عطّله للحفاظ على تاريخ الحضور")
                s.delete(d)
            elif action in ("test","clock") and ident:
                if needs_key:
                    if action != "test" or not form.get("key"):
                        raise ValueError("أدخل مفتاح الاتصال في بطاقة الجهاز ثم اختبره أولاً.")
                    key_text = form["key"]
                    if not key_text.isascii() or not key_text.isdecimal() or len(key_text)>10 or int(key_text)>2147483647:
                        raise ValueError("أدخل مفتاح الاتصال بالأرقام الإنجليزية فقط ضمن المجال المسموح.")
                    # SQLAlchemy commits only after a successful authenticated read
                    # and serial verification. A failure leaves the ciphertext intact.
                    d.secret = cfg.CIPHER.encrypt(str(int(key_text)).encode()).decode()
                info = terminals.inspect_device(d,adjust=action=="clock")
                d.serial = info["serial"]
                s.commit()
                return page(request,"devices",info=info,tested=d,**options(s))
            else:
                raise ValueError("عملية غير صالحة")
            s.commit()
        request.session["flash"] = "تم تحديث الأجهزة"
    except IntegrityError:
        s.rollback()
        request.session["flash"] = "الاسم أو العنوان والمنفذ أو الرقم التسلسلي مستخدم مسبقاً"
    except SQLAlchemyError:
        s.rollback()
        request.session["flash"] = "تعذر حفظ العملية في قاعدة البيانات"
    except Exception as exc:
        s.rollback()
        msg = terminals.describe(exc)[:400]
        if action == "test" and form.get("key") is not None:
            if "unauthenticated" in msg.lower():
                msg = "رفض الجهاز مفتاح الاتصال. تأكّد من قيمة Comm Key المضبوطة على الجهاز. لم يُحفظ المفتاح."
            elif "Serial mismatch" in msg:
                msg = "الرقم التسلسلي مختلف عن الجهاز المسجّل. تحقّق من عنوان الجهاز. لم يُحفظ المفتاح."
            elif isinstance(exc, (TimeoutError, ConnectionError, OSError)):
                msg = "تعذّر الوصول إلى الجهاز. تحقق من العنوان والمنفذ وشبكة الجهاز. لم يُحفظ المفتاح."
            else:
                msg = "تعذّر اختبار الاتصال. تحقّق من العنوان ومفتاح الجهاز. لم يُحفظ المفتاح."
        elif not cfg.MOCK and "unauthenticated" in msg.lower():
            msg = "رفض الجهاز مفتاح الاتصال. أدخل Comm Key في تعديل الإعدادات، احفظ الجهاز وأعد الاختبار. " + msg
        elif not cfg.MOCK and isinstance(exc,(TimeoutError,ConnectionError,OSError)):
            msg = "تعذّر الاتصال. تحقّق من عنوان الجهاز والمنفذ واتصال شبكة الجهاز. " + msg
        request.session["flash"] = msg
    return redirect("/devices")

@app.post("/manage/{kind}",dependencies=auth)
def manage(kind:str,request:Request,form=Depends(form_data),s=Depends(session)):
    try:
        with exclusive():
            if kind=="employee":
                code = required(form,"code",64)
                e = existing(s,Employee,code) if form.get("edit") else Employee(code=code)
                e.name = required(form,"name")
                e.department = required(form,"department")
                e.shift_id = existing(s,Shift,int(form["shift"])).id
                e.home_id = existing(s,Device,int(form["home"])).id if form.get("home") else None
                e.active = "active" in form
                e.since = day_value(required(form,"since"))
                e.edited = True
                s.add(e)
            elif kind=="shift":
                t = existing(s,Shift,int(form["id"])) if form.get("id") else Shift()
                t.name = required(form,"name")
                t.start = time.fromisoformat(required(form,"start"))
                t.end = time.fromisoformat(required(form,"end"))
                t.grace = number(form,"grace",0,720)
                if t.start.tzinfo or t.end.tzinfo or t.end<=t.start or (
                    t.end.hour*60+t.end.minute-t.start.hour*60-t.start.minute<=t.grace):
                    raise ValueError("اختر وردية تنتهي في اليوم نفسه بعد انتهاء السماح")
                s.add(t)
            elif kind=="holiday":
                day = day_value(required(form,"day"))
                if form.get("delete"):
                    s.delete(existing(s,Holiday,day))
                else:
                    s.add(Holiday(day=day,name=required(form,"name")))
            else:
                raise HTTPException(404)
            s.commit()
        request.session["flash"] = "تم الحفظ"
    except IntegrityError:
        s.rollback()
        request.session["flash"] = "هذا السجل موجود أو مرتبط بسجل آخر"
    except (ValueError,KeyError) as exc:
        s.rollback()
        request.session["flash"] = str(exc)[:200] or "تحقق من الحقول"
    return redirect("/employees" if kind=="employee" else "/rules")
