"""Production WSGI application for the existing Water Intelligence portals.

The packaged forecasts and map snapshots remain immutable. Accounts and server-side
sessions are stored in SQL. Nothing under the database or source tree is served
unless it is an explicitly authorized research asset.
"""
import hashlib
import hmac
import html
import os
import re
import secrets
import time
from pathlib import Path, PurePosixPath

from flask import Flask, abort, g, redirect, request, send_file, session
from sqlalchemy import (BigInteger, CheckConstraint, Column, ForeignKey, Integer, MetaData, String,
                        Table, create_engine, delete, select)
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.security import check_password_hash, generate_password_hash

ROOT = Path(__file__).resolve().parent
ROLES = {'farmer', 'developer'}
PUBLIC = {'index.html','login.html','login.js','landing.css','landing.js','landing_preview.js','motion.css','motion.js','polish.css','polish.js','portals.css','dashboard.css','user.html','user.js','user.css','user_snapshot.js','DASHBOARD_GUIDE.md','FULLY_MODIFIED_README.md'}
FARMER = {'farmer.html','farmer.js','farmer_snapshot.js','farmer_reuse_snapshot.js'}
SHARED = {'gis_ui.js','reuse_solver.js','reuse_ui.js','irrigation_recommender.js','irrigation_ui.js'}
DEVELOPER = {'dashboard.html','dashboard.js','dashboard_snapshot.js','gis_snapshot.js','reuse_snapshot.js','reuse_solver_v2.js','legacy_dashboard.html','app.js'}
DEV_DIRS = {'dashboard_data','data','gis_handoff','reuse_optimization','groundwater_v3','lake_v2','lake_v3','lake_hybrid','lake_upgrade','doddabele_stp_model','MAIN-EL-CLAUDE','LAKE MODEL AND CSV','stitch_watershed_management_dashboard'}
DEV_EXT = {'.csv','.json','.geojson','.md','.png','.jpg','.jpeg','.svg','.pdf','.txt','.html','.js','.css','.tif'}
COOKIE_NAME = 'water_session'
SESSION_SECONDS = 8 * 3600
PASSWORD_MIN = 10
metadata = MetaData()
users = Table('users', metadata,
    Column('username_key', String(40), primary_key=True),
    Column('username', String(40), nullable=False),
    Column('role', String(16), nullable=False),
    Column('password_hash', String(512), nullable=False),
    Column('created_at', BigInteger, nullable=False),
    CheckConstraint("role IN ('farmer', 'developer')",name='valid_role'))
sessions = Table('water_sessions', metadata,
    Column('token_hash', String(64), primary_key=True),
    Column('username_key', String(40), ForeignKey('users.username_key', ondelete='CASCADE'), nullable=False),
    Column('expires_at', BigInteger, nullable=False, index=True))
attempts = Table('login_attempts', metadata,
    Column('scope', String(64), primary_key=True),
    Column('window_start', BigInteger, primary_key=True),
    Column('count', Integer, nullable=False))

def normalize_url(url):
    # Render supplies PostgreSQL URLs. Explicitly choose the installed psycopg driver.
    if url.startswith('postgres://'):
        return 'postgresql+psycopg://' + url[len('postgres://'):]
    if url.startswith('postgresql://'):
        return 'postgresql+psycopg://' + url[len('postgresql://'):]
    return url

def username_ok(v):
    return bool(re.fullmatch(r'[A-Za-z0-9_.-]{3,40}', v or ''))

def password_ok(v):
    return isinstance(v, str) and PASSWORD_MIN <= len(v) <= 128

def developer_invite_ok(configured, supplied):
    # Fail closed when the administrator has not configured a strong invite.
    return (isinstance(configured,str) and 24<=len(configured)<=256
            and isinstance(supplied,str) and 24<=len(supplied)<=256
            and hmac.compare_digest(configured.encode('utf-8'),supplied.encode('utf-8')))

def digest(value):
    return hashlib.sha256(value.encode('utf-8')).hexdigest()

def access_level(relative):
    if relative in PUBLIC: return 'public'
    if relative in FARMER: return 'farmer'
    if relative in SHARED: return 'shared'
    if relative in DEVELOPER: return 'developer'
    p = PurePosixPath(relative)
    if len(p.parts)>1 and p.parts[0] in DEV_DIRS and p.suffix.lower() in DEV_EXT and not any(
        x.startswith('.') or x in {'portal_state','__pycache__','node_modules'} for x in p.parts
    ):
        return 'developer'
    return None

def allowed(level, role):
    return level=='public' or (level=='shared' and role in ROLES) or level==role

def engine_for(url):
    url=normalize_url(url)
    if not url.startswith(('postgresql+psycopg://','sqlite:')):
        raise RuntimeError('DATABASE_URL must use PostgreSQL (or local SQLite for testing).')
    return create_engine(url, pool_pre_ping=True)

def create_schema(engine):
    metadata.create_all(engine)

def create_account(engine, username, password, role):
    if not username_ok(username) or not password_ok(password) or role not in ROLES:
        return 'format'
    try:
        with engine.begin() as conn:
            conn.execute(users.insert().values(username_key=username.casefold(),username=username,
                role=role,password_hash=generate_password_hash(password),created_at=int(time.time())))
    except IntegrityError:
        return 'exists'
    return 'created'

def bootstrap_developer(engine, username, password):
    """Only provision the first developer. Never replace a user's existing password."""
    with engine.connect() as conn:
        if conn.execute(select(users.c.username_key).where(users.c.role=='developer').limit(1)).first():
            return 'already_provisioned'
    if not username and not password:
        return 'not_configured'
    # Report the failing rule without printing account details. An invalid or
    # missing initial credential must not take the public/farmer app offline.
    valid_username,valid_password=username_ok(username),password_ok(password)
    if not valid_username and not valid_password:
        return 'invalid_username_and_password'
    if not valid_username:
        return 'invalid_username'
    if not valid_password:
        return 'invalid_password'
    result=create_account(engine,username,password,'developer')
    return 'username_conflict' if result=='exists' else result

def rate_allowed(engine, key, limit):
    now=int(time.time())
    window=now-now%60
    scope=digest(key)
    dialect=engine.dialect.name
    if dialect=='postgresql':
        from sqlalchemy.dialects.postgresql import insert
    else:
        from sqlalchemy.dialects.sqlite import insert
    stmt=insert(attempts).values(scope=scope,window_start=window,count=1)
    stmt=stmt.on_conflict_do_update(index_elements=[attempts.c.scope,attempts.c.window_start],
        set_={'count':attempts.c.count+1}).returning(attempts.c.count)
    with engine.begin() as conn:
        count=conn.execute(stmt).scalar_one()
        # Bounded persistence; only the current and previous two windows are needed.
        conn.execute(delete(attempts).where(attempts.c.window_start < window-180))
    return count<=limit

def create_app(config=None):
    app=Flask(__name__, static_folder=None)
    default_secret=os.environ.get('SECRET_KEY','')
    external_host=os.environ.get('RENDER_EXTERNAL_HOSTNAME','')
    hosts=[x.strip() for x in os.environ.get('TRUSTED_HOSTS','').split(',') if x.strip()]
    if external_host: hosts.append(external_host)
    app.config.update(
        SECRET_KEY=default_secret,
        DATABASE_URL=os.environ.get('DATABASE_URL',''),
        DEVELOPER_INVITE_CODE=os.environ.get('DEVELOPER_INVITE_CODE',''),
        SESSION_COOKIE_NAME='water_csrf',
        SESSION_COOKIE_SECURE=True, SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE='Strict',
        MAX_CONTENT_LENGTH=8192, MAX_FORM_MEMORY_SIZE=8192, MAX_FORM_PARTS=10,
        TRUSTED_HOSTS=list(dict.fromkeys(['localhost','127.0.0.1']+hosts)),
        TRUST_PROXY=os.environ.get('TRUST_PROXY','0')=='1',
    )
    if config: app.config.update(config)
    if not isinstance(app.secret_key,str) or len(app.secret_key)<32:
        raise RuntimeError('Set a strong SECRET_KEY of at least 32 characters.')
    if not app.config['DATABASE_URL']:
        raise RuntimeError('Set DATABASE_URL. Production should use persistent PostgreSQL.')
    if app.config['TRUST_PROXY']:
        # Render service traffic arrives through its TLS-terminating reverse proxy.
        app.wsgi_app=ProxyFix(app.wsgi_app,x_proto=1)
    engine=engine_for(app.config['DATABASE_URL'])
    app.extensions['water_engine']=engine
    dummy_hash=generate_password_hash(secrets.token_urlsafe(24))

    def principal():
        if 'water_user' in g: return g.water_user
        token=request.cookies.get(COOKIE_NAME,'')
        g.water_user=None
        if not token or len(token)>128: return None
        now=int(time.time())
        with engine.connect() as conn:
            row=conn.execute(select(users.c.username_key,users.c.username,users.c.role)
                .select_from(sessions.join(users,sessions.c.username_key==users.c.username_key))
                .where(sessions.c.token_hash==digest(token),sessions.c.expires_at>now)).mappings().first()
        if row is not None: g.water_user=dict(row)
        return g.water_user

    def revoke():
        token=request.cookies.get(COOKIE_NAME,'')
        if token and len(token)<=128:
            with engine.begin() as conn:
                conn.execute(delete(sessions).where(sessions.c.token_hash==digest(token)))

    def csrf():
        if 'csrf' not in session: session['csrf']=secrets.token_urlsafe(32)
        return session['csrf']

    def require_csrf():
        sent=request.form.get('csrf_token','')
        expected=session.get('csrf','')
        if not sent or not expected or not hmac.compare_digest(sent.encode('utf8'),expected.encode('utf8')): abort(403)
        if request.headers.get('Sec-Fetch-Site')=='cross-site': abort(403)
        origin=request.headers.get('Origin')
        if origin and origin.rstrip('/')!=request.host_url.rstrip('/'): abort(403)

    @app.after_request
    def headers(response):
        response.headers['X-Content-Type-Options']='nosniff'
        response.headers['Referrer-Policy']='same-origin'
        response.headers['X-Frame-Options']='DENY'
        response.headers['Permissions-Policy']='camera=(), microphone=(), geolocation='+('(self)' if request.path=='/farmer.html' else '()')
        # Existing legacy map uses these specific CDN libraries and tile providers.
        # The ordinary portals only need self-hosted scripts and the farmer's
        # existing weather request to Open-Meteo for a public watershed centroid.
        legacy=request.path in ('/legacy_dashboard.html','/stitch_watershed_management_dashboard/code.html')
        scripts="'self' 'unsafe-inline' https://unpkg.com https://cdn.jsdelivr.net https://cdn.tailwindcss.com" if legacy else "'self'"
        styles="'self' 'unsafe-inline' https://unpkg.com https://fonts.googleapis.com" if legacy else "'self' 'unsafe-inline'"
        images="'self' data: blob: https://*.basemaps.cartocdn.com https://unpkg.com https://lh3.googleusercontent.com" if legacy else "'self' data: blob:"
        fonts="'self' data: https://fonts.gstatic.com" if legacy else "'self' data:"
        response.headers['Content-Security-Policy']=f"default-src 'self'; script-src {scripts}; style-src {styles}; img-src {images}; connect-src 'self' https://api.open-meteo.com; font-src {fonts}; object-src 'none'; base-uri 'self'; frame-ancestors 'none'; form-action 'self'"
        if app.config['SESSION_COOKIE_SECURE']:
            response.headers['Strict-Transport-Security']='max-age=31536000; includeSubDomains'
        response.headers['Cache-Control']='no-store'
        return response

    @app.get('/healthz')
    def health():
        try:
            with engine.connect() as conn: conn.execute(select(users.c.username_key).limit(1))
            return {'status':'ok'}
        except SQLAlchemyError:
            return {'status':'unavailable'},503

    @app.errorhandler(403)
    def forbidden(_):
        return 'Access denied or form expired. Return to the login page and try again.',403

    @app.errorhandler(429)
    def limited(_):
        return 'Too many attempts. Please try again in a minute.',429

    @app.post('/login')
    @app.post('/register')
    def authenticate():
        require_csrf()
        role=request.form.get('role','farmer')
        username=request.form.get('username','')
        password=request.form.get('password','')
        if role not in ROLES: abort(403)
        # Durable counters by account and network peer, without storing plaintext identifiers.
        peer=request.remote_addr or 'unknown'
        scope=role+':'+username.casefold()[:40]
        if not rate_allowed(engine,'peer:'+peer,120) or not rate_allowed(engine,'account:'+scope,8):
            return redirect('/login.html?role='+role+'&message=limited',303)
        if request.path=='/register':
            if role=='developer':
                if not rate_allowed(engine,'developer-registration:'+peer,6):
                    return redirect('/login.html?role=developer&mode=register&message=limited',303)
                invite=app.config['DEVELOPER_INVITE_CODE']
                if not isinstance(invite,str) or not 24<=len(invite)<=256:
                    return redirect('/login.html?role=developer&mode=register&message=invite_unconfigured',303)
                if not developer_invite_ok(invite,request.form.get('invite_code','')):
                    return redirect('/login.html?role=developer&mode=register&message=invite_invalid',303)
            result=create_account(engine,username,password,role)
            return redirect('/login.html?role='+role+('&mode=register' if result!='created' else '')+'&message='+result,303)
        with engine.connect() as conn:
            row=conn.execute(select(users).where(users.c.username_key==username.casefold())).mappings().first() if username_ok(username) else None
        valid=check_password_hash(row['password_hash'] if row else dummy_hash,password[:128]) if isinstance(password,str) else False
        if not (row and valid and password_ok(password) and row['role']==role):
            return redirect('/login.html?role='+role+'&message=invalid',303)
        revoke()
        session.clear()
        token=secrets.token_urlsafe(32)
        now=int(time.time())
        with engine.begin() as conn:
            conn.execute(delete(sessions).where(sessions.c.expires_at<=now))
            conn.execute(sessions.insert().values(token_hash=digest(token),username_key=row['username_key'],expires_at=now+SESSION_SECONDS))
        response=redirect('/dashboard.html' if role=='developer' else '/farmer.html',303)
        response.set_cookie(COOKIE_NAME,token,max_age=SESSION_SECONDS,httponly=True,secure=app.config['SESSION_COOKIE_SECURE'],samesite='Strict',path='/')
        return response

    @app.post('/logout')
    def logout():
        require_csrf()
        revoke()
        session.clear()
        response=redirect('/index.html',303)
        response.delete_cookie(COOKIE_NAME,path='/',secure=app.config['SESSION_COOKIE_SECURE'],httponly=True,samesite='Strict')
        return response

    @app.get('/')
    @app.get('/<path:relative>')
    def files(relative='index.html'):
        if '\\' in relative or any(x in ('','.','..') for x in relative.split('/')): abort(404)
        level=access_level(relative)
        if not level: abort(404)
        user=principal() if level!='public' else None
        role=user['role'] if user else None
        if not allowed(level,role):
            if relative in ('dashboard.html','farmer.html','legacy_dashboard.html'):
                desired='farmer' if relative=='farmer.html' else 'developer'
                return redirect('/login.html?role='+desired+'&message='+('forbidden' if user else 'required'),303)
            abort(403)
        path=(ROOT/relative).resolve()
        if not path.is_relative_to(ROOT) or not path.is_file(): abort(404)
        if relative in ('login.html','dashboard.html','farmer.html'):
            raw=path.read_text(encoding='utf-8')
            hidden='<input type="hidden" name="csrf_token" value="'+html.escape(csrf(),quote=True)+'">'
            raw=re.sub(r'(<form\b[^>]*\bmethod="post"[^>]*>)',lambda m:m.group(1)+hidden,raw,flags=re.I)
            return app.response_class(raw,mimetype='text/html')
        return send_file(path,conditional=True)

    return app
