#!/data/data/com.termux/files/usr/bin/bash
set -e
cd ~/TLT-ARENA

echo "TLT ARENA: Supabase removal and local admin setup"

# Backup
STAMP=$(date +%Y%m%d-%H%M%S)
cp index.html "index-backup-$STAMP.html"
cp admin.html "admin-backup-$STAMP.html"

mkdir -p data assets/news
[ -f data/news.json ] || echo '[]' > data/news.json

# Remove Supabase from the public website and use static JSON instead
python - <<'PY'
from pathlib import Path
import re

p=Path("index.html")
s=p.read_text()

s=re.sub(r'<script[^>]*src=["\'][^"\']*supabase[^"\']*["\'][^>]*>\s*</script>', '', s, flags=re.I)
s=re.sub(r'const\s+SUPABASE_URL\s*=\s*["\'][^"\']*["\']\s*;', '', s)
s=re.sub(r'const\s+SUPABASE_KEY\s*=\s*["\'][^"\']*["\']\s*;', '', s)
s=re.sub(r'const\s+db\s*=\s*window\.supabase\.createClient\([^;]*\)\s*;', """
const db = {
  from: function(){
    const q = {
      status: null,
      eq: function(k,v){ if(k==='status') this.status=v; return this; },
      order: function(){ return this; },
      then: function(resolve,reject){
        fetch('./data/news.json')
          .then(r=>r.ok?r.json():[])
          .then(rows=>resolve({
            data: rows.filter(x=>!this.status || x.status===this.status)
              .sort((a,b)=>(b.published_at||b.created_at||'').localeCompare(a.published_at||a.created_at||'')),
            error:null
          })).catch(reject);
      }
    };
    return {select:()=>q};
  }
};
""", s)
s=s.replace('নিউজ লোড করা যাচ্ছে না। সংযোগ বা Supabase সেটিং পরীক্ষা করতে হবে।',
            'এখনো কোনো প্রকাশিত নিউজ নেই।')
p.write_text(s)
PY

# Local-only admin dashboard
cat > admin.html <<'HTML'
<!DOCTYPE html>
<html lang="bn">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>TLT ARENA Admin</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#090909;color:#fff;font-family:Arial,sans-serif;padding:20px}
main{max-width:650px;margin:25px auto;background:#151515;padding:22px;border:1px solid #444;border-radius:15px}
h2{color:#b99aff}input,textarea,select,button{width:100%;padding:13px;margin:8px 0;border-radius:8px;border:1px solid #555;background:#222;color:white}
button{background:#7040c8;border:0;font-weight:bold;cursor:pointer}
small{color:#aaa}.item{padding:12px;border:1px solid #444;border-radius:9px;margin:10px 0}
img{max-width:100%;max-height:180px;display:block;margin:8px 0}
#panel{display:none}.danger{background:#9c3030}.status{color:#b99aff}
</style>
</head>
<body><main>
<h2>TLT ARENA — ADMIN</h2>
<section id="login">
<p>Local Admin Login</p>
<input id="password" type="password" placeholder="Admin password">
<button onclick="login()">LOGIN</button>
<p id="msg" class="status"></p>
</section>
<section id="panel">
<h3>Publish News</h3>
<input id="title" placeholder="News title">
<input id="summary" placeholder="Short summary">
<textarea id="content" rows="5" placeholder="News details"></textarea>
<select id="category"><option>Esports News</option><option>Tournament</option><option>Announcement</option></select>
<input id="photo" type="file" accept="image/*">
<button onclick="saveNews()">PUBLISH NEWS</button>
<hr>
<h3>Published / Saved News</h3>
<div id="items"></div>
<button onclick="publish()">PUBLISH WEBSITE TO GITHUB</button>
<button class="danger" onclick="logout()">LOGOUT</button>
<p id="msg2" class="status"></p>
</section></main>
<script>
async function api(url,opts={}){
 const r=await fetch(url,{...opts,headers:{'Content-Type':'application/json',...(opts.headers||{})}});
 const d=await r.json();if(!r.ok)throw Error(d.error||'Request failed');return d;
}
async function login(){
 try{await api('/api/login',{method:'POST',body:JSON.stringify({password:password.value})});
 loginBox();load();}
 catch(e){msg.textContent=e.message;}
}
function loginBox(){loginSection.style.display='none';panel.style.display='block';}
const loginSection=document.getElementById('login');
async function load(){
 try{let d=await api('/api/news');items.innerHTML='';
 d.forEach(n=>{let el=document.createElement('div');el.className='item';
 el.innerHTML='<b></b><p></p><button class="danger">DELETE</button>';
 el.querySelector('b').textContent=n.title;el.querySelector('p').textContent=n.summary||'';
 el.querySelector('button').onclick=()=>del(n.id);items.appendChild(el);});
 }catch(e){msg2.textContent=e.message;}
}
async function saveNews(){
 try{
 let file=photo.files[0],image='';
 if(file){image=await new Promise((ok,no)=>{let r=new FileReader();r.onload=()=>ok(r.result);r.onerror=no;r.readAsDataURL(file);});}
 await api('/api/news',{method:'POST',body:JSON.stringify({
 title:title.value,summary:summary.value,content:content.value,
 category:category.value,image
 })});
 title.value=summary.value=content.value='';photo.value='';
 msg2.textContent='News saved.';load();
 }catch(e){msg2.textContent=e.message;}
}
async function del(id){if(!confirm('Delete this news?'))return;
 try{await api('/api/delete',{method:'POST',body:JSON.stringify({id})});load();}
 catch(e){msg2.textContent=e.message;}}
async function publish(){try{let d=await api('/api/publish',{method:'POST',body:'{}'});msg2.textContent=d.message;}
 catch(e){msg2.textContent=e.message;}}
async function logout(){await api('/api/logout',{method:'POST',body:'{}'});location.reload();}
(async()=>{try{await api('/api/news');loginBox();load();}catch(e){}})();
</script></body></html>
HTML

# Local Termux admin server; listens only on this phone
cat > local_admin.py <<'PY'
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from pathlib import Path
import json, secrets, hashlib, os, base64, subprocess, uuid, mimetypes
ROOT=Path(__file__).resolve().parent
PASSFILE=ROOT/'.admin_password'
if not PASSFILE.exists():
    PASSFILE.write_text(secrets.token_urlsafe(12))
PASSWORD=PASSFILE.read_text().strip()
SESSIONS=set()

def read_news():
    p=ROOT/'data/news.json'
    try:return json.loads(p.read_text())
    except:return []

def write_news(rows):
    (ROOT/'data/news.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2))

class Handler(SimpleHTTPRequestHandler):
    def __init__(self,*a,**kw):super().__init__(*a,directory=str(ROOT),**kw)
    def send_json(self,obj,status=200):
        b=json.dumps(obj,ensure_ascii=False).encode()
        self.send_response(status);self.send_header('Content-Type','application/json; charset=utf-8')
        self.send_header('Content-Length',str(len(b)));self.end_headers();self.wfile.write(b)
    def body(self):
        n=int(self.headers.get('Content-Length',0))
        return json.loads(self.rfile.read(n) or b'{}')
    def logged(self):
        c=self.headers.get('Cookie','')
        token=c.split('tlt_session=',1)[-1].split(';')[0] if 'tlt_session=' in c else ''
        return token in SESSIONS
    def do_GET(self):
        if self.path=='/api/news':
            if not self.logged():return self.send_json({'error':'Please login'},401)
            return self.send_json(read_news())
        if self.path.startswith('/api/'):return self.send_json({'error':'Not found'},404)
        return super().do_GET()
    def do_POST(self):
        try:
            data=self.body()
            if self.path=='/api/login':
                if not secrets.compare_digest(str(data.get('password','')),PASSWORD):
                    return self.send_json({'error':'Wrong password'},403)
                token=secrets.token_urlsafe(32);SESSIONS.add(token)
                self.send_json({'ok':True})
                self.send_header('Set-Cookie',f'tlt_session={token}; HttpOnly; SameSite=Strict; Path=/')
                return
            if self.path=='/api/logout':
                c=self.headers.get('Cookie','')
                token=c.split('tlt_session=',1)[-1].split(';')[0] if 'tlt_session=' in c else ''
                SESSIONS.discard(token);return self.send_json({'ok':True})
            if not self.logged():return self.send_json({'error':'Login required'},401)
            if self.path=='/api/news':
                title=str(data.get('title','')).strip()
                if not title:return self.send_json({'error':'Title required'},400)
                image_url=''
                raw=data.get('image','')
                if raw.startswith('data:image/'):
                    header,encoded=raw.split(',',1)
                    ext='png' if 'png' in header else 'jpg'
                    name=uuid.uuid4().hex+'.'+ext
                    (ROOT/'assets/news'/name).write_bytes(base64.b64decode(encoded))
                    image_url='./assets/news/'+name
                rows=read_news()
                rows.insert(0,{'id':uuid.uuid4().hex,'title':title,
                    'summary':data.get('summary',''),'content':data.get('content',''),
                    'category':data.get('category','Esports News'),'status':'published',
                    'image_url':image_url,'published_at':__import__('datetime').datetime.now().isoformat(),
                    'created_at':__import__('datetime').datetime.now().isoformat()})
                write_news(rows);return self.send_json({'ok':True})
            if self.path=='/api/delete':
                write_news([x for x in read_news() if x.get('id')!=data.get('id')])
                return self.send_json({'ok':True})
            if self.path=='/api/publish':
                try:
                    subprocess.run(['git','add','index.html','data/news.json','assets/news'],
                                   cwd=ROOT,check=True,capture_output=True,text=True)
                    subprocess.run(['git','commit','-m','Update TLT ARENA news'],
                                   cwd=ROOT,check=True,capture_output=True,text=True)
                    subprocess.run(['git','push'],cwd=ROOT,check=True,capture_output=True,text=True)
                    return self.send_json({'message':'Published! Website update is being deployed.'})
                except subprocess.CalledProcessError as e:
                    return self.send_json({'error':'Git publish failed. Check Git setup in Termux.'},500)
            return self.send_json({'error':'Unknown request'},404)
        except Exception as e:return self.send_json({'error':str(e)},500)
    def log_message(self,*a):pass

print('\\nTLT ARENA local admin is ready.')
print('Admin password:',PASSWORD)
print('Open on this phone: http://127.0.0.1:8765/admin.html')
print('Keep Termux running while using the dashboard.\\n')
ThreadingHTTPServer(('127.0.0.1',8765),Handler).serve_forever()
PY

# Ignore local-only server and password
touch .gitignore
grep -qxF '.admin_password' .gitignore || echo '.admin_password' >> .gitignore
grep -qxF 'local_admin.py' .gitignore || echo 'local_admin.py' >> .gitignore
grep -qxF 'migrate.sh' .gitignore || echo 'migrate.sh' >> .gitignore

echo
echo "Checking active files..."
if grep -qiE 'supabase|createClient|SUPABASE_KEY|SUPABASE_URL' index.html admin.html; then
  echo "WARNING: Supabase reference remains in active files. Backup files were not changed."
else
  echo "Supabase removed from active index.html and admin.html."
fi

echo
echo "Setup complete. Starting local admin..."
python local_admin.py
