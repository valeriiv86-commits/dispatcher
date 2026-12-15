"""Standalone marketplace pilot. Never opens the existing dispatcher DB."""
import hashlib
import os
import secrets
import sqlite3
from contextlib import contextmanager, asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, Header, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from .security import hash_password, verify_password, DUMMY_HASH

CATEGORIES = ("Электрика", "Сантехника", "Сборка мебели", "Ремонт", "Грузчики", "Сварка", "Монтаж", "Уборка", "Строительство", "Другое")
SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts (
 id INTEGER PRIMARY KEY, login TEXT NOT NULL UNIQUE, password_hash TEXT NOT NULL,
 name TEXT NOT NULL, role TEXT NOT NULL CHECK(role IN ('customer','worker')),
 city TEXT NOT NULL, specialty TEXT NOT NULL DEFAULT '', bio TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS tokens (
 digest TEXT PRIMARY KEY, account_id INTEGER NOT NULL REFERENCES accounts(id), expires TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS jobs (
 id INTEGER PRIMARY KEY, customer_id INTEGER NOT NULL REFERENCES accounts(id),
 title TEXT NOT NULL, description TEXT NOT NULL, city TEXT NOT NULL, category TEXT NOT NULL,
 budget INTEGER NOT NULL CHECK(budget>0), status TEXT NOT NULL DEFAULT 'open'
 CHECK(status IN ('open','assigned','submitted','done','cancelled')),
 worker_id INTEGER REFERENCES accounts(id), agreed_price INTEGER,
 created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS offers (
 id INTEGER PRIMARY KEY, job_id INTEGER NOT NULL REFERENCES jobs(id), worker_id INTEGER NOT NULL REFERENCES accounts(id),
 price INTEGER NOT NULL CHECK(price>0), note TEXT NOT NULL, UNIQUE(job_id,worker_id)
);
CREATE TABLE IF NOT EXISTS offer_messages (
 id INTEGER PRIMARY KEY, offer_id INTEGER NOT NULL REFERENCES offers(id),
 author_id INTEGER NOT NULL REFERENCES accounts(id),
 body TEXT NOT NULL, created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS ix_offer_messages ON offer_messages(offer_id,id);
CREATE TABLE IF NOT EXISTS worker_details (
 account_id INTEGER PRIMARY KEY REFERENCES accounts(id),
 experience INTEGER NOT NULL DEFAULT 0 CHECK(experience BETWEEN 0 AND 80),
 price_from INTEGER NOT NULL DEFAULT 0 CHECK(price_from>=0),
 services TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS reviews (
 id INTEGER PRIMARY KEY, job_id INTEGER NOT NULL REFERENCES jobs(id),
 author_id INTEGER NOT NULL REFERENCES accounts(id), recipient_id INTEGER NOT NULL REFERENCES accounts(id),
 score INTEGER NOT NULL CHECK(score BETWEEN 1 AND 5), note TEXT NOT NULL,
 UNIQUE(job_id,author_id), CHECK(author_id<>recipient_id)
);
"""
class Register(BaseModel):
    login: str = Field(min_length=3,max_length=64,pattern=r"^[a-zA-Z0-9_.-]+$")
    password: str = Field(min_length=10,max_length=128)
    name: str = Field(min_length=2,max_length=80)
    role: Literal["customer","worker"]
    city: str = Field(min_length=2,max_length=80)
    specialty: str = Field(default="",max_length=80)
    bio: str = Field(default="",max_length=500)
class Login(BaseModel):
    login: str = Field(max_length=64)
    password: str = Field(max_length=128)
class Job(BaseModel):
    title: str = Field(min_length=4,max_length=120)
    description: str = Field(min_length=10,max_length=1500)
    city: str = Field(min_length=2,max_length=80)
    category: str
    budget: int = Field(gt=0,le=10000000)
class Offer(BaseModel):
    price: int = Field(gt=0,le=10000000)
    note: str = Field(default="",max_length=500)
class Accept(BaseModel):
    offer_id: int = Field(gt=0)
class Review(BaseModel):
    score: int = Field(ge=1,le=5)
    note: str = Field(default="",max_length=500)

class ProfileUpdate(BaseModel):
    city: str = Field(min_length=2,max_length=80)
    specialty: str = Field(max_length=80)
    bio: str = Field(default="",max_length=500)
    experience: int = Field(default=0,ge=0,le=80)
    price_from: int = Field(default=0,ge=0,le=10000000)
    services: str = Field(default="",max_length=1000)
class Message(BaseModel):
    body: str = Field(min_length=1,max_length=1500)

def now():
    return datetime.now(timezone.utc).isoformat()
def digest(s):
    return hashlib.sha256(s.encode()).hexdigest()
def clean(s):
    value=s.strip()
    if not value:
        raise HTTPException(422,"Пустое поле")
    return value
def category(s):
    if s not in CATEGORIES:
        raise HTTPException(422,"Неизвестная категория")
    return s
def fail(status,detail):
    raise HTTPException(status,detail)
def obj(row):
    return dict(row)

def create_app(path=None):
    dbpath = Path(path or os.getenv("UMELEC_DB_PATH") or Path(__file__).resolve().parents[2]/"data"/"umelec_lab.db")
    if dbpath.name=="dispatcher.db":
        raise RuntimeError("The live dispatcher database is forbidden")
    @contextmanager
    def db(write=False):
        conn=sqlite3.connect(dbpath, timeout=10)
        conn.row_factory=sqlite3.Row
        conn.create_function("fold",1,lambda s:(s or "").casefold(),deterministic=True)
        conn.execute("PRAGMA foreign_keys=ON")
        try:
            if write:
                conn.execute("BEGIN IMMEDIATE")
            yield conn
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.close()
    @asynccontextmanager
    async def lifespan(app):
        dbpath.parent.mkdir(parents=True,exist_ok=True)
        with db() as c:
            c.executescript(SCHEMA)
        yield
    app=FastAPI(title="Умелец — тестовая площадка",lifespan=lifespan)
    def user(c,authorization):
        if not authorization or not authorization.startswith("Bearer "):
            fail(401,"Войдите в аккаунт")
        row=c.execute("SELECT a.* FROM accounts a JOIN tokens t ON t.account_id=a.id WHERE t.digest=? AND t.expires>?",(digest(authorization[7:]),now())).fetchone()
        if not row:
            fail(401,"Войдите в аккаунт")
        return row
    def account(c,aid):
        row=c.execute("""SELECT a.id,a.name,a.role,a.city,a.specialty,a.bio,
            (SELECT ROUND(AVG(score),2) FROM reviews WHERE recipient_id=a.id) AS rating,
            (SELECT COUNT(*) FROM reviews WHERE recipient_id=a.id) AS review_count,
            (SELECT COUNT(*) FROM jobs WHERE worker_id=a.id AND status='done') AS completed,
            COALESCE(d.experience,0) AS experience, COALESCE(d.price_from,0) AS price_from,
            COALESCE(d.services,'') AS services
            FROM accounts a LEFT JOIN worker_details d ON d.account_id=a.id WHERE a.id=?""",(aid,)).fetchone()
        return obj(row)
    def getjob(c,jid):
        row=c.execute("SELECT * FROM jobs WHERE id=?",(jid,)).fetchone()
        if not row:
            fail(404,"Заявка не найдена")
        return row
    def role(u,expected):
        if u["role"]!=expected:
            fail(403,"Недостаточно прав")
    def session(c,aid):
        token=secrets.token_urlsafe(32)
        expiry=(datetime.now(timezone.utc)+timedelta(hours=12)).isoformat()
        c.execute("INSERT INTO tokens VALUES (?,?,?)",(digest(token),aid,expiry))
        return {"token":token,"account":account(c,aid)}
    @app.get("/api/categories")
    def categories():
        return list(CATEGORIES)
    @app.post("/api/register",status_code=201)
    def register(data:Register):
        name,city=clean(data.name),clean(data.city)
        specialty=category(data.specialty) if data.role=="worker" else ""
        hashed=hash_password(data.password)
        with db(True) as c:
            try:
                cur=c.execute("INSERT INTO accounts(login,password_hash,name,role,city,specialty,bio) VALUES (?,?,?,?,?,?,?)",(data.login.lower(),hashed,name,data.role,city,specialty,data.bio.strip()))
            except sqlite3.IntegrityError:
                fail(409,"Логин занят")
            return session(c,cur.lastrowid)
    @app.post("/api/login")
    def login(data:Login):
        with db() as c:
            row=c.execute("SELECT * FROM accounts WHERE login=?",(data.login.lower(),)).fetchone()
        valid=verify_password(data.password,row["password_hash"] if row else DUMMY_HASH)
        if not row or not valid:
            fail(401,"Неверный логин или пароль")
        with db(True) as c:
            return session(c,row["id"])
    @app.post("/api/logout")
    def logout(authorization:str|None=Header(default=None)):
        with db(True) as c:
            user(c,authorization)
            c.execute("DELETE FROM tokens WHERE digest=?",(digest(authorization[7:]),))
        return {"ok":True}
    @app.get("/api/me")
    def me(authorization:str|None=Header(default=None)):
        with db() as c:
            return account(c,user(c,authorization)["id"])
    @app.put("/api/me/profile")
    def edit_profile(data:ProfileUpdate,authorization:str|None=Header(default=None)):
        with db(True) as c:
            u=user(c,authorization);role(u,"worker")
            c.execute("UPDATE accounts SET city=?,specialty=?,bio=? WHERE id=?",
                      (clean(data.city),category(data.specialty),data.bio.strip(),u["id"]))
            c.execute("""INSERT INTO worker_details(account_id,experience,price_from,services)
                         VALUES(?,?,?,?) ON CONFLICT(account_id) DO UPDATE SET
                         experience=excluded.experience,price_from=excluded.price_from,services=excluded.services""",
                      (u["id"],data.experience,data.price_from,data.services.strip()))
            return account(c,u["id"])
    @app.get("/api/workers")
    def workers(city:str=Query("",max_length=80),specialty:str=Query("",max_length=80),
                q:str=Query("",max_length=120),sort:Literal["rating","price","recent"]="rating"):
        order={"rating":"rating DESC NULLS LAST, reviews DESC, a.id DESC",
               "price":"CASE WHEN COALESCE(d.price_from,0)=0 THEN 1 ELSE 0 END, d.price_from, a.id DESC",
               "recent":"a.id DESC"}[sort]
        city,q=city.strip().casefold(),q.strip().casefold()
        with db() as c:
            rows=c.execute("""SELECT a.id,
                  (SELECT AVG(score) FROM reviews WHERE recipient_id=a.id) AS rating,
                  (SELECT COUNT(*) FROM reviews WHERE recipient_id=a.id) AS reviews
                  FROM accounts a LEFT JOIN worker_details d ON d.account_id=a.id
                  WHERE a.role='worker' AND (?='' OR fold(a.city)=?) AND (?='' OR a.specialty=?)
                  AND (?='' OR instr(fold(a.name||' '||a.specialty||' '||a.bio||' '||COALESCE(d.services,'')),?)>0)
                  ORDER BY """+order+" LIMIT 100",(city,city,specialty,specialty,q,q)).fetchall()
            return [account(c,r["id"]) for r in rows]
    @app.get("/api/profiles/{aid}")
    def public_profile(aid:int):
        with db() as c:
            if not c.execute("SELECT 1 FROM accounts WHERE id=? AND role='worker'",(aid,)).fetchone():
                fail(404,"Специалист не найден")
            return account(c,aid)
    @app.get("/api/jobs")
    def jobs(city:str="",category_filter:str=Query("",alias="category")):
        with db() as c:
            return [obj(r) for r in c.execute("SELECT id,title,description,city,category,budget,status,created FROM jobs WHERE status='open' AND (?='' OR city=?) AND (?='' OR category=?) ORDER BY id DESC LIMIT 100",(city,city,category_filter,category_filter))]
    @app.get("/api/mine")
    def mine(authorization:str|None=Header(default=None)):
        with db() as c:
            u=user(c,authorization)
            rows=c.execute("SELECT * FROM jobs WHERE customer_id=? OR worker_id=? OR id IN (SELECT job_id FROM offers WHERE worker_id=? AND jobs.status='open') ORDER BY id DESC LIMIT 100",(u["id"],u["id"],u["id"]))
            result=[]
            for row in rows:
                j=obj(row)
                j["offers"]=[obj(o)|{"worker":account(c,o["worker_id"])} for o in c.execute("SELECT * FROM offers WHERE job_id=? AND (?=1 OR worker_id=?) ORDER BY price,id",(row["id"],int(row["customer_id"]==u["id"]),u["id"]))]
                j["reviewed"]=bool(c.execute("SELECT 1 FROM reviews WHERE job_id=? AND author_id=?",(row["id"],u["id"])).fetchone())
                result.append(j)
            return result
    @app.post("/api/jobs",status_code=201)
    def create_job(data:Job,authorization:str|None=Header(default=None)):
        with db(True) as c:
            u=user(c,authorization);role(u,"customer")
            cur=c.execute("INSERT INTO jobs(customer_id,title,description,city,category,budget) VALUES (?,?,?,?,?,?)",(u["id"],clean(data.title),clean(data.description),clean(data.city),category(data.category),data.budget))
            return obj(getjob(c,cur.lastrowid))
    @app.post("/api/jobs/{jid}/offer",status_code=201)
    def offer(jid:int,data:Offer,authorization:str|None=Header(default=None)):
        with db(True) as c:
            u=user(c,authorization);role(u,"worker")
            j=getjob(c,jid)
            if j["status"]!="open" or j["customer_id"]==u["id"]:
                fail(409,"Заявка закрыта для предложений")
            try:
                cur=c.execute("INSERT INTO offers(job_id,worker_id,price,note) VALUES (?,?,?,?)",(jid,u["id"],data.price,data.note.strip()))
            except sqlite3.IntegrityError:
                fail(409,"Вы уже предложили цену")
            return {"id":cur.lastrowid}
    def chat_access(c,oid,u):
        row=c.execute("""SELECT o.id,o.worker_id,j.customer_id,j.status,j.worker_id AS chosen
                         FROM offers o JOIN jobs j ON j.id=o.job_id WHERE o.id=?""",(oid,)).fetchone()
        if not row or u["id"] not in (row["worker_id"],row["customer_id"]):
            fail(404,"Диалог не найден")
        return row
    @app.get("/api/offers/{oid}/messages")
    def messages(oid:int,authorization:str|None=Header(default=None)):
        with db() as c:
            u=user(c,authorization);chat_access(c,oid,u)
            rows=c.execute("SELECT id,author_id,body,created FROM offer_messages WHERE offer_id=? ORDER BY id DESC LIMIT 100",(oid,)).fetchall()
            return [obj(r) for r in reversed(rows)]
    @app.post("/api/offers/{oid}/messages",status_code=201)
    def send_message(oid:int,data:Message,authorization:str|None=Header(default=None)):
        with db(True) as c:
            u=user(c,authorization);row=chat_access(c,oid,u)
            if row["status"]!="open" and not (row["status"] in ("assigned","submitted") and row["chosen"]==row["worker_id"]):
                fail(409,"Диалог закрыт для новых сообщений")
            cur=c.execute("INSERT INTO offer_messages(offer_id,author_id,body) VALUES(?,?,?)",
                          (oid,u["id"],clean(data.body)))
            return {"id":cur.lastrowid}
    @app.post("/api/jobs/{jid}/accept")
    def accept(jid:int,data:Accept,authorization:str|None=Header(default=None)):
        with db(True) as c:
            u=user(c,authorization);j=getjob(c,jid)
            if j["customer_id"]!=u["id"]:
                fail(403,"Только заказчик")
            if j["status"]!="open":
                fail(409,"Исполнитель уже выбран или заявка закрыта")
            o=c.execute("SELECT * FROM offers WHERE id=? AND job_id=?",(data.offer_id,jid)).fetchone()
            if not o:
                fail(404,"Предложение не найдено")
            c.execute("UPDATE jobs SET status='assigned',worker_id=?,agreed_price=? WHERE id=?",(o["worker_id"],o["price"],jid))
            return obj(getjob(c,jid))
    @app.post("/api/jobs/{jid}/review",status_code=201)
    def review(jid:int,data:Review,authorization:str|None=Header(default=None)):
        with db(True) as c:
            u=user(c,authorization);j=getjob(c,jid)
            if u["id"] not in (j["customer_id"],j["worker_id"]):
                fail(403,"Только участник заказа")
            if j["status"]!="done":
                fail(409,"Сначала завершите заказ")
            recipient=j["worker_id"] if u["id"]==j["customer_id"] else j["customer_id"]
            try:
                c.execute("INSERT INTO reviews(job_id,author_id,recipient_id,score,note) VALUES (?,?,?,?,?)",(jid,u["id"],recipient,data.score,data.note.strip()))
            except sqlite3.IntegrityError:
                fail(409,"Отзыв уже оставлен")
            return account(c,recipient)
    @app.post("/api/jobs/{jid}/{action}")
    def transition(jid:int,action:Literal["submit","complete","cancel"],authorization:str|None=Header(default=None)):
        with db(True) as c:
            u=user(c,authorization);j=getjob(c,jid)
            expected,target,aid={"submit":("assigned","submitted",j["worker_id"]),"complete":("submitted","done",j["customer_id"]),"cancel":("open","cancelled",j["customer_id"])}[action]
            if aid!=u["id"]:
                fail(403,"Нет полномочий")
            if j["status"]!=expected:
                fail(409,"Недопустимый статус")
            c.execute("UPDATE jobs SET status=? WHERE id=?",(target,jid))
            return obj(getjob(c,jid))
    @app.get("/api/profiles/{aid}/reviews")
    def reviews(aid:int):
        with db() as c:
            return [obj(r) for r in c.execute("SELECT score,note FROM reviews WHERE recipient_id=? ORDER BY id DESC LIMIT 50",(aid,))]
    static=Path(__file__).parent/"marketplace_static"
    app.mount("/assets",StaticFiles(directory=static),name="assets")
    @app.get("/",include_in_schema=False)
    def home():
        return FileResponse(static/"index.html")
    return app

app=create_app()
