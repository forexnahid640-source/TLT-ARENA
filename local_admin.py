
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from pathlib import Path
from datetime import datetime, timedelta
import json, secrets, uuid, base64, re, hashlib, sqlite3, mimetypes, os, time

R=Path(__file__).resolve().parent
DATA=R/"admin_data"; UPLOAD=R/"admin_uploads"
DATA.mkdir(exist_ok=True); UPLOAD.mkdir(exist_ok=True)
P=R/".admin_password"
if not P.exists():
    P.write_text(secrets.token_urlsafe(20))
PASSWORD=P.read_text().strip()
DB=R/"accounts.sqlite3"
KINDS=["maps","banners","news","matches","live","sitebanners"]
SLOT_FILE=DATA/"tournament_slots.json"
SLOT_DEFAULT={"br":{"5:00 PM":12,"8:00 PM":12,"11:00 PM":12},"cs":{"THURSDAY":12,"FRIDAY":12},"lone":{"available":12}}
if not SLOT_FILE.exists(): SLOT_FILE.write_text(json.dumps(SLOT_DEFAULT,indent=2))
def read_slots():
    try:
        x=json.loads(SLOT_FILE.read_text())
        for k,v in SLOT_DEFAULT.items():
            if k not in x: x[k]=v.copy()
        return x
    except: return json.loads(json.dumps(SLOT_DEFAULT))


def conn():
    c=sqlite3.connect(DB); c.row_factory=sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    return c

with conn() as c:
    c.execute("""CREATE TABLE IF NOT EXISTS users(
      id TEXT PRIMARY KEY, username TEXT UNIQUE COLLATE NOCASE,
      salt TEXT, password_hash TEXT, created TEXT, active INTEGER DEFAULT 1)""")
    c.execute("""CREATE TABLE IF NOT EXISTS sessions(
      token_hash TEXT PRIMARY KEY, user_id TEXT, expires REAL)""")

for k in KINDS:
    f=DATA/(k+".json")
    if not f.exists(): f.write_text("[]")


with conn() as c:
    c.execute("""CREATE TABLE IF NOT EXISTS visitor_events(
        day TEXT NOT NULL,
        visitor_hash TEXT NOT NULL,
        period TEXT NOT NULL,
        PRIMARY KEY(day, visitor_hash)
    )""")
    c.execute("""CREATE TABLE IF NOT EXISTS visitor_presence(
        visitor_hash TEXT PRIMARY KEY,
        last_seen REAL NOT NULL
    )""")

def read(k):
    try: return json.loads((DATA/(k+".json")).read_text())
    except: return []
def save(k,items):
    (DATA/(k+".json")).write_text(json.dumps(items,ensure_ascii=False,indent=2))
def pw_hash(password,salt):
    return hashlib.scrypt(password.encode(),salt=bytes.fromhex(salt),n=2**14,r=8,p=1).hex()
def token_hash(t): return hashlib.sha256(t.encode()).hexdigest()

class Handler(SimpleHTTPRequestHandler):
    def __init__(self,*a,**kw): super().__init__(*a,directory=str(R),**kw)
    def log_message(self,*a): pass
    def sendj(self,obj,code=200,extra=None):
        raw=json.dumps(obj,ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type","application/json; charset=utf-8")
        self.send_header("Access-Control-Allow-Origin","https://forexnahid640-source.github.io")
        self.send_header("Access-Control-Allow-Credentials","true")
        self.send_header("Vary","Origin")
        self.send_header("Content-Length",str(len(raw)))
        if extra:
            for k,v in extra.items(): self.send_header(k,v)
        self.end_headers(); self.wfile.write(raw)
    def body(self):
        n=int(self.headers.get("Content-Length",0))
        if n>150*1024*1024: raise ValueError("Request too large (150MB maximum)")
        return json.loads(self.rfile.read(n) or b"{}")
    def cookie(self,name):
        for x in self.headers.get("Cookie","").split(";"):
            if x.strip().startswith(name+"="): return x.strip().split("=",1)[1]
        return ""
    def secure(self):
        return self.headers.get("X-Forwarded-Proto","").lower()=="https"
    def setcookie(self,name,value,age):
        s=f"{name}={value}; Path=/; HttpOnly; Max-Age={age}"
        if name in ("tltvisitor","tltadmin"):
            s+="; SameSite=None; Secure"
        else:
            s+="; SameSite=Lax"
            if self.secure(): s+="; Secure"
        return s
    def visitor(self):
        t=self.cookie("tltvisitor")
        if not t: return None
        with conn() as c:
            row=c.execute("""SELECT u.id,u.username,u.created,u.active
              FROM sessions s JOIN users u ON u.id=s.user_id
              WHERE s.token_hash=? AND s.expires>?""",(token_hash(t),time.time())).fetchone()
        return dict(row) if row and row["active"] else None
    def admin(self):
        return self.cookie("tltadmin") in ADMIN_SESSIONS
    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin","https://forexnahid640-source.github.io")
        self.send_header("Access-Control-Allow-Credentials","true")
        self.send_header("Access-Control-Allow-Methods","GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers","Content-Type")
        self.send_header("Access-Control-Max-Age","600")
        self.end_headers()
    def do_GET(self):
        path=self.path.split("?",1)[0]

        if path == "/api/visitor-stats":
            now = time.time()
            local = datetime.utcnow() + timedelta(hours=6)
            day = local.strftime("%Y-%m-%d")
            hour = local.hour
            if 5 <= hour < 12:
                period = "morning"
            elif 12 <= hour < 17:
                period = "afternoon"
            elif 17 <= hour < 21:
                period = "evening"
            else:
                period = "night"

            forwarded = self.headers.get("X-Forwarded-For","")
            ip = forwarded.split(",")[0].strip() or self.client_address[0]
            ua = self.headers.get("User-Agent","")
            visitor_hash = hashlib.sha256(
                (ip + "|" + ua).encode()
            ).hexdigest()

            with conn() as c:
                c.execute(
                    "INSERT OR IGNORE INTO visitor_events VALUES(?,?,?)",
                    (day, visitor_hash, period)
                )
                c.execute(
                    """INSERT INTO visitor_presence VALUES(?,?)
                    ON CONFLICT(visitor_hash) DO UPDATE SET last_seen=excluded.last_seen""",
                    (visitor_hash, now)
                )
                total = c.execute(
                    "SELECT COUNT(DISTINCT visitor_hash) FROM visitor_events"
                ).fetchone()[0]
                online = c.execute(
                    "SELECT COUNT(*) FROM visitor_presence WHERE last_seen>?",
                    (now-300,)
                ).fetchone()[0]
                rows = c.execute(
                    "SELECT period,COUNT(*) FROM visitor_events WHERE day=? GROUP BY period",
                    (day,)
                ).fetchall()

            periods = {k: 0 for k in ("morning","afternoon","evening","night")}
            periods.update({r[0]:r[1] for r in rows})
            return self.sendj({
                "ok":True,
                "total_visitors":total,
                "online_now":online,
                "periods":periods,
                "date":day
            })

        if path=="/api/public-slots":
            return self.sendj(read_slots())
        if path=="/api/me":
            u=self.visitor()
            return self.sendj({"logged_in":bool(u),"user":u})
        if path=="/api/public-news":
            return self.sendj([x for x in read("news") if str(x.get("status","")).lower() in ("published","live")])
        if path.startswith("/api/"):
            if not self.admin(): return self.sendj({"error":"Admin login required"},401)
            kind=path.rsplit("/",1)[-1]
            if kind=="slots": return self.sendj(read_slots())
            if kind in KINDS: return self.sendj(read(kind))
            if kind=="users":
                with conn() as c:
                    rows=c.execute("SELECT id,username,created,active FROM users ORDER BY created DESC").fetchall()
                return self.sendj([dict(x) for x in rows])
            if kind=="status": return self.sendj({"ok":True,"sections":KINDS+["users"]})
            return self.sendj({"error":"Not found"},404)
        if path=="/": self.path="/index.html"
        if path in ("/admin.htmL","/admin-backup.html","/admin-old-disabled-backup.html") or "admin-backup" in path:
            return self.send_error(404)
        return super().do_GET()
    def do_POST(self):
        try:
            d=self.body(); path=self.path.split("?",1)[0]
            if path=="/api/register":
                name=str(d.get("username","")).strip()
                password=str(d.get("password",""))
                if not re.fullmatch(r"[A-Za-z0-9_]{3,20}",name):
                    return self.sendj({"error":"Username: 3-20 letters, numbers or _"},400)
                if len(password)<8 or len(password)>128:
                    return self.sendj({"error":"Password must be 8-128 characters"},400)
                salt=secrets.token_hex(16); uid=uuid.uuid4().hex
                try:
                    with conn() as c:
                        c.execute("INSERT INTO users(id,username,salt,password_hash,created) VALUES(?,?,?,?,?)",
                          (uid,name,salt,pw_hash(password,salt),datetime.utcnow().isoformat()))
                except sqlite3.IntegrityError:
                    return self.sendj({"error":"Username already exists"},409)
                t=secrets.token_urlsafe(32)
                with conn() as c:
                    c.execute("INSERT INTO sessions VALUES(?,?,?)",(token_hash(t),uid,time.time()+30*86400))
                return self.sendj({"ok":True},extra={"Set-Cookie":self.setcookie("tltvisitor",t,2592000)})
            if path=="/api/login":
                name=str(d.get("username","")).strip(); password=str(d.get("password",""))
                with conn() as c:
                    u=c.execute("SELECT * FROM users WHERE username=? COLLATE NOCASE",(name,)).fetchone()
                if not u or not u["active"] or not secrets.compare_digest(pw_hash(password,u["salt"]),u["password_hash"]):
                    return self.sendj({"error":"Wrong username or password"},403)
                t=secrets.token_urlsafe(32)
                with conn() as c:
                    c.execute("INSERT INTO sessions VALUES(?,?,?)",(token_hash(t),u["id"],time.time()+30*86400))
                return self.sendj({"ok":True},extra={"Set-Cookie":self.setcookie("tltvisitor",t,2592000)})
            if path=="/api/visitor-logout":
                t=self.cookie("tltvisitor")
                with conn() as c: c.execute("DELETE FROM sessions WHERE token_hash=?",(token_hash(t),))
                return self.sendj({"ok":True},extra={"Set-Cookie":self.setcookie("tltvisitor","",0)})
            if path=="/api/login-admin":
                if not secrets.compare_digest(str(d.get("password","")),PASSWORD):
                    return self.sendj({"error":"Wrong admin password"},403)
                t=secrets.token_urlsafe(32); ADMIN_SESSIONS.add(t)
                return self.sendj({"ok":True},extra={"Set-Cookie":self.setcookie("tltadmin",t,86400)})
            if path=="/api/logout":
                ADMIN_SESSIONS.discard(self.cookie("tltadmin"))
                return self.sendj({"ok":True},extra={"Set-Cookie":self.setcookie("tltadmin","",0)})
            if not self.admin(): return self.sendj({"error":"Admin login required"},401)
            if path=="/api/slots":
                d=self.body()
                data=d.get("slots",{})
                try:
                    clean={"br":{},"cs":{},"lone":{}}
                    for key in ("5:00 PM","8:00 PM","11:00 PM"):
                        clean["br"][key]=max(0,min(12,int(data["br"][key])))
                    for key in ("THURSDAY","FRIDAY"):
                        clean["cs"][key]=max(0,min(12,int(data["cs"][key])))
                    clean["lone"]["available"]=max(0,min(12,int(data["lone"]["available"])))
                    SLOT_FILE.write_text(json.dumps(clean,ensure_ascii=False,indent=2))
                    return self.sendj({"ok":True,"slots":clean})
                except: return self.sendj({"error":"Invalid slot numbers"},400)
            if path=="/api/user-action":
                uid=str(d.get("id","")); action=d.get("action")
                with conn() as c:
                    if action=="delete":
                        c.execute("DELETE FROM sessions WHERE user_id=?",(uid,))
                        c.execute("DELETE FROM users WHERE id=?",(uid,))
                    elif action=="toggle":
                        c.execute("UPDATE users SET active=CASE active WHEN 1 THEN 0 ELSE 1 END WHERE id=?",(uid,))
                    else: return self.sendj({"error":"Invalid action"},400)
                return self.sendj({"ok":True})
            if path=="/api/save":
                kind=str(d.get("kind",""))
                if kind not in KINDS: return self.sendj({"error":"Invalid section"},400)
                title=str(d.get("title","")).strip()
                if not title: return self.sendj({"error":"Title is required"},400)
                image_url=str(d.get("image_url","")); image=d.get("image","")
                video_url=str(d.get("video_url","")); video=d.get("video","")
                # TLT_VIDEO_UPLOAD_V1
                if video:
                    m=re.match(r"^data:video/mp4;base64,(.+)$",video,re.S)
                    if not m: return self.sendj({"error":"Only MP4 video uploads are supported"},400)
                    content=base64.b64decode(m.group(1),validate=True)
                    if len(content)>100*1024*1024: return self.sendj({"error":"Video must be under 100MB"},400)
                    fn=uuid.uuid4().hex+".mp4"
                    (UPLOAD/fn).write_bytes(content)
                    video_url="./admin_uploads/"+fn

                if image:
                    m=re.match(r"^data:image/(png|jpeg|jpg|webp);base64,(.+)$",image,re.S)
                    if not m: return self.sendj({"error":"Invalid image"},400)
                    content=base64.b64decode(m.group(2),validate=True)
                    if len(content)>5*1024*1024: return self.sendj({"error":"Image must be under 5MB"},400)
                    ext="jpg" if m.group(1) in ("jpeg","jpg") else m.group(1)
                    fn=uuid.uuid4().hex+"."+ext; (UPLOAD/fn).write_bytes(content)
                    image_url="./admin_uploads/"+fn
                items=read(kind); iid=str(d.get("id") or uuid.uuid4().hex)
                now=datetime.now().isoformat()
                item={"id":iid,"title":title,"description":str(d.get("description","")),
                  "code":str(d.get("code","")),"date":str(d.get("date","")),
                  "time":str(d.get("time","")),"link":str(d.get("link","")),
                  "status":str(d.get("status","Published")),
                  **({"category": str(d.get("category","general")).lower()
                      if str(d.get("category","general")).lower() in ("general","sports")
                      else "general"} if kind=="news" else {}),
                  "image_url":image_url,"video_url":video_url,"updated_at":now}
                old=next((x for x in items if x.get("id")==iid),None)
                if old and not video_url: item["video_url"]=old.get("video_url","")
                item["created_at"]=old.get("created_at",now) if old else now
                items=[item if x.get("id")==iid else x for x in items]
                if not old: items.insert(0,item)
                save(kind,items); return self.sendj({"ok":True,"item":item})
            if path=="/api/delete":
                kind=str(d.get("kind",""))
                if kind not in KINDS: return self.sendj({"error":"Invalid section"},400)
                save(kind,[x for x in read(kind) if x.get("id")!=d.get("id")])
                return self.sendj({"ok":True})
            return self.sendj({"error":"Not found"},404)
        except Exception as e:
            return self.sendj({"error":str(e)},500)

ADMIN_SESSIONS=set()
print("TLT ARENA SERVER: http://127.0.0.1:8765")
ThreadingHTTPServer(("127.0.0.1",8765),Handler).serve_forever()
