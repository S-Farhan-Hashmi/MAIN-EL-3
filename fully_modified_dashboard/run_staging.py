"""Windows/macOS/Linux local-only testing of the production routes with SQLite.

This does not bind to a public interface and must not be used for internet hosting.
"""
import argparse
import getpass
import os
import secrets
from pathlib import Path
from sqlalchemy import select
from production_app import ROOT,create_app,create_schema,bootstrap_developer,users

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port',type=int,default=8001)
    args=parser.parse_args()
    state=ROOT/'portal_state'
    state.mkdir(exist_ok=True)
    key_file=state/'staging_secret'
    if not key_file.exists():
        key_file.write_text(secrets.token_urlsafe(48),encoding='utf8')
    app=create_app(dict(SECRET_KEY=key_file.read_text(encoding='utf8'),
        DATABASE_URL='sqlite:///'+(state/'staging.sqlite3').as_posix(),
        SESSION_COOKIE_SECURE=False,TRUSTED_HOSTS=['localhost','127.0.0.1'],TRUST_PROXY=False))
    engine=app.extensions['water_engine'];create_schema(engine)
    with engine.connect() as conn:
        exists=conn.execute(select(users.c.username_key).where(users.c.role=='developer').limit(1)).first()
    if not exists:
        username=os.environ.get('BOOTSTRAP_DEVELOPER_USERNAME') or input('Choose a local test developer username: ').strip()
        password=os.environ.get('BOOTSTRAP_DEVELOPER_PASSWORD') or getpass.getpass('Choose a local test developer password (10+ characters): ')
        result=bootstrap_developer(engine,username,password)
        if result!='created':
            raise RuntimeError('Local developer creation failed: '+result)
    print(f'Local staging portal: http://127.0.0.1:{args.port}/',flush=True)
    app.run(host='127.0.0.1',port=args.port,debug=False,use_reloader=False)

if __name__=='__main__': main()
