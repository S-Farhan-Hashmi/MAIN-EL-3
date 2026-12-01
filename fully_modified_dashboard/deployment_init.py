"""Initialize the persistent database, optionally provisioning the first developer."""
import os
from production_app import engine_for, create_schema, bootstrap_developer

def main():
    url=os.environ.get('DATABASE_URL','')
    if not url: raise RuntimeError('DATABASE_URL is required.')
    engine=engine_for(url)
    create_schema(engine)
    result=bootstrap_developer(engine,os.environ.get('BOOTSTRAP_DEVELOPER_USERNAME',''),
                               os.environ.get('BOOTSTRAP_DEVELOPER_PASSWORD',''))
    print('Database ready; developer provisioning:',result,flush=True)
    warnings={
        'not_configured':'Developer bootstrap not configured; no developer access has been granted.',
        'invalid_username':'Developer username must be 3–40 ASCII letters, digits, dots, underscores or hyphens, without spaces.',
        'invalid_password':'Developer password must be 10–128 characters.',
        'invalid_username_and_password':'Both developer username and password are invalid: username 3–40 permitted characters; password 10–128 characters.',
        'username_conflict':'The requested username is already in use. Choose a different developer username.',
    }
    if result in warnings:
        print('SETUP REQUIRED:',warnings[result],
              'Public and farmer portals remain available. Correct the secret configuration and redeploy.',flush=True)
    engine.dispose()

if __name__=='__main__': main()
