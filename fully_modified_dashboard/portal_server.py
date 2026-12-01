"""Local role-gated research portals. Run with Python 3.10+; no third-party dependencies.
This is a loopback-only development server, not a production authentication service.
"""
import argparse, getpass, hashlib, hmac, http.cookies, mimetypes, os, re, secrets, sqlite3, threading, time, urllib.parse
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from contextlib import contextmanager

ROOT=Path(__file__).resolve().parent
STATE=ROOT/'portal_state'
ITERATIONS=310_000
ROLES={'farmer','developer'}
PUBLIC={'index.html','login.html','login.js','landing.css','landing.js','landing_preview.js','motion.css','motion.js','polish.css','polish.js','portals.css','dashboard.css','user.html','user.js','user.css','user_snapshot.js','DASHBOARD_GUIDE.md','FULLY_MODIFIED_README.md'}
FARMER={'farmer.html','farmer.js','farmer_snapshot.js','farmer_reuse_snapshot.js','gis_ui.js','reuse_solver.js','reuse_ui.js','irrigation_recommender.js','irrigation_ui.js'}
DEV_ONLY={'dashboard.html','dashboard.js','dashboard_snapshot.js','gis_snapshot.js','reuse_snapshot.js','reuse_solver_v2.js','legacy_dashboard.html','app.js'}
DEV_EXT={'.csv','.json','.geojson','.md','.png','.jpg','.jpeg','.svg','.pdf','.txt','.html','.js','.css','.tif'}
def username_ok(v): return bool(re.fullmatch(r'[A-Za-z0-9_.-]{3,40}',v or ''))
def password_ok(v): return isinstance(v,str) and 10<=len(v)<=128
def developer_invite_ok(configured,supplied):
    return isinstance(configured,str) and 24<=len(configured)<=256 and isinstance(supplied,str) and 24<=len(supplied)<=256 and hmac.compare_digest(configured.encode('utf-8'),supplied.encode('utf-8'))
def derive(password,salt): return hashlib.pbkdf2_hmac('sha256',password.encode('utf-8'),salt,ITERATIONS)

class Accounts:
    def __init__(self,db):
        self.db=Path(db); self.db.parent.mkdir(parents=True,exist_ok=True)
        with self.connect() as c:c.execute('CREATE TABLE IF NOT EXISTS users (username TEXT PRIMARY KEY COLLATE NOCASE, role TEXT NOT NULL CHECK(role IN (\'farmer\',\'developer\')), salt BLOB NOT NULL, password_hash BLOB NOT NULL)')
        self.sessions={}; self.lock=threading.Lock(); self.attempts={}
        self.dummy_salt=secrets.token_bytes(16)
    @contextmanager
    def connect(self):
        connection=sqlite3.connect(self.db)
        try:
            with connection:yield connection
        finally:connection.close()
    def create(self,username,password,role):
        if not username_ok(username) or not password_ok(password) or role not in ROLES:return 'format'
        salt=secrets.token_bytes(16); digest=derive(password,salt)
        try:
            with self.connect() as c:c.execute('INSERT INTO users VALUES (?,?,?,?)',(username,role,salt,digest))
        except sqlite3.IntegrityError:return 'exists'
        return 'created'
    def has_developer(self):
        with self.connect() as c:return c.execute("SELECT 1 FROM users WHERE role='developer' LIMIT 1").fetchone() is not None
    def verify(self,username,password,role):
        if not username_ok(username) or not password_ok(password) or role not in ROLES:return None
        with self.connect() as c:row=c.execute('SELECT username,role,salt,password_hash FROM users WHERE username=?',(username,)).fetchone()
        digest=derive(password,row[2] if row else self.dummy_salt)
        if row and hmac.compare_digest(digest,row[3]) and row[1]==role:return {'username':row[0],'role':row[1]}
        return None
    def issue(self,user):
        token=secrets.token_urlsafe(32); now=time.monotonic()
        with self.lock:
            self.sessions={k:v for k,v in self.sessions.items() if v[1]>now}
            self.sessions[token]=(user,now+8*3600)
        return token
    def principal(self,token):
        with self.lock:
            row=self.sessions.get(token)
            return row[0] if row and row[1]>time.monotonic() else None
    def revoke(self,token):
        with self.lock:self.sessions.pop(token,None)
    def allowed_attempt(self,ip):
        now=time.monotonic()
        with self.lock:
            recent=[t for t in self.attempts.get(ip,[]) if now-t<60]
            if len(recent)>=8:return False
            self.attempts[ip]=recent+[now];return True

def access_for(relative):
    if relative in PUBLIC:return 'public'
    if relative in FARMER:return 'farmer_or_developer' if relative in {'gis_ui.js','dashboard.css','reuse_solver.js','reuse_ui.js','irrigation_recommender.js','irrigation_ui.js'} else 'farmer'
    if relative in DEV_ONLY:return 'developer'
    # Developer data exports only; never serve account state, code, credentials or directory listings.
    parts=Path(relative).parts
    if parts and not any(p.startswith('.') or p in {'portal_state','__pycache__','node_modules'} for p in parts) and Path(relative).suffix.lower() in DEV_EXT and len(parts)>1:return 'developer'
    return None

def can_access(level,role):return level=='public' or level=='farmer_or_developer' and role in ROLES or level==role

class PortalHandler(BaseHTTPRequestHandler):
    server_version='WaterPortal/1.0'
    def log_message(self,fmt,*args):
        # Do not log passwords, cookies or submitted form contents.
        super().log_message(fmt,*args)
    @property
    def accounts(self):return self.server.accounts
    def host_ok(self):return self.headers.get('Host','').lower() in {f'localhost:{self.server.server_port}',f'127.0.0.1:{self.server.server_port}'}
    def cookie(self):
        try:
            cookies=http.cookies.SimpleCookie(self.headers.get('Cookie',''));return cookies['water_session'].value if 'water_session' in cookies else ''
        except http.cookies.CookieError:return ''
    def headers_common(self):
        self.send_header('X-Content-Type-Options','nosniff');self.send_header('Referrer-Policy','same-origin');self.send_header('X-Frame-Options','DENY');self.send_header('Cache-Control','no-store')
    def redirect(self,path,cookie=None):
        self.send_response(303);self.headers_common();self.send_header('Location',path)
        if cookie is not None:self.send_header('Set-Cookie',cookie)
        self.end_headers()
    def reply(self,status,content,ctype='text/plain; charset=utf-8'):
        self.send_response(status);self.headers_common();self.send_header('Content-Type',ctype);self.send_header('Content-Length',str(len(content)));self.end_headers()
        if self.command!='HEAD':self.wfile.write(content)
    def route_file(self):
        if not self.host_ok():self.reply(400,b'Invalid local host.');return
        raw=urllib.parse.unquote(urllib.parse.urlsplit(self.path).path)
        relative=raw.lstrip('/') or 'index.html'
        if '\\' in relative or '\x00' in relative or any(p in ('.','..','') for p in relative.split('/')):self.reply(404,b'Not found.');return
        level=access_for(relative); user=self.accounts.principal(self.cookie()); role=user['role'] if user else None
        if level is None:self.reply(404,b'Not found.');return
        if not can_access(level,role):
            if relative in ('dashboard.html','farmer.html','legacy_dashboard.html'):
                desired='farmer' if relative=='farmer.html' else 'developer'
                self.redirect('/login.html?role='+desired+'&message='+('forbidden' if user else 'required'))
            else:self.reply(403,b'Access denied.')
            return
        candidate=(ROOT/relative).resolve()
        if not candidate.is_relative_to(ROOT) or not candidate.is_file():self.reply(404,b'Not found.');return
        ctype=mimetypes.guess_type(candidate.name)[0] or 'application/octet-stream'
        if candidate.suffix=='.js':ctype='text/javascript; charset=utf-8'
        elif ctype.startswith('text/'):ctype+='; charset=utf-8'
        self.reply(200,candidate.read_bytes(),ctype)
    do_GET=route_file
    do_HEAD=route_file
    def do_POST(self):
        if not self.host_ok():self.reply(400,b'Invalid local host.');return
        host=self.headers.get('Host','').lower(); origin=self.headers.get('Origin')
        if origin and origin.lower()!=f'http://{host}' or self.headers.get('Sec-Fetch-Site')=='cross-site':self.reply(403,b'Cross-site request rejected.');return
        try:length=int(self.headers.get('Content-Length','0'))
        except ValueError:length=-1
        if not 0<=length<=8192:self.reply(413,b'Form too large.');return
        path=urllib.parse.urlsplit(self.path).path
        if path=='/logout':
            self.accounts.revoke(self.cookie()); self.redirect('/index.html','water_session=; Path=/; HttpOnly; SameSite=Strict; Max-Age=0');return
        if path not in ('/login','/register'):self.reply(404,b'Not found.');return
        if not self.headers.get('Content-Type','').startswith('application/x-www-form-urlencoded'):self.reply(415,b'Unsupported form type.');return
        try:form=urllib.parse.parse_qs(self.rfile.read(length).decode('utf-8'),max_num_fields=8,keep_blank_values=True)
        except (ValueError,UnicodeDecodeError):self.reply(400,b'Invalid form.');return
        get=lambda k:form.get(k,[''])[0]
        role=get('role') if get('role') in ROLES else 'farmer'
        if not self.accounts.allowed_attempt(self.client_address[0]):self.redirect(f'/login.html?role={role}&message=limited');return
        if path=='/register':
            if get('role') not in ROLES:self.reply(403,b'Access denied.');return
            if role=='developer':
                invite=os.environ.get('DEVELOPER_INVITE_CODE','')
                if not 24<=len(invite)<=256:self.redirect('/login.html?role=developer&mode=register&message=invite_unconfigured');return
                if not developer_invite_ok(invite,get('invite_code')):self.redirect('/login.html?role=developer&mode=register&message=invite_invalid');return
            result=self.accounts.create(get('username'),get('password'),role)
            extra='&mode=register' if result!='created' else ''
            self.redirect(f'/login.html?role={role}{extra}&message={result}');return
        user=self.accounts.verify(get('username'),get('password'),role)
        if not user:self.redirect(f'/login.html?role={role}&message=invalid');return
        self.accounts.revoke(self.cookie()); token=self.accounts.issue(user)
        self.redirect('/dashboard.html' if user['role']=='developer' else '/farmer.html',f'water_session={token}; Path=/; HttpOnly; SameSite=Strict; Max-Age=28800')

def provision(accounts):
    print('Create a developer account (minimum 10-character password).')
    while True:
        name=input('Developer username: ').strip(); pw=getpass.getpass('Password: '); confirm=getpass.getpass('Confirm password: ')
        if pw!=confirm:print('Passwords differ. Try again.');continue
        result=accounts.create(name,pw,'developer')
        if result=='created':print('Developer account created.');return
        print('Username already exists.' if result=='exists' else 'Invalid username or password length.')

def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('command',nargs='?',choices=['serve','create-developer'],default='serve');parser.add_argument('--port',type=int,default=8000);args=parser.parse_args()
    accounts=Accounts(STATE/'accounts.sqlite3')
    if args.command=='create-developer' or not accounts.has_developer():provision(accounts)
    if args.command=='create-developer':return
    server=ThreadingHTTPServer(('127.0.0.1',args.port),PortalHandler);server.accounts=accounts
    print(f'Open http://127.0.0.1:{args.port}/ in your browser. Local only; Ctrl+C to stop.',flush=True)
    try:server.serve_forever()
    except KeyboardInterrupt:pass
    finally:server.server_close()

if __name__=='__main__':main()
