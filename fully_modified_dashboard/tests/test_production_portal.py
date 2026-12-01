import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
"""Production route, role, session persistence, asset and CSRF regression tests."""
import re
import tempfile
import unittest
from pathlib import Path
from sqlalchemy import select
from production_app import create_app, create_schema, bootstrap_developer, users, sessions

class HostedPortalTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.config={'TESTING':True,'SECRET_KEY':'test-only-secret-not-used-in-deployment-123456',
            'DATABASE_URL':'sqlite:///'+str(Path(self.temp.name)/'test.sqlite3'),
            'TRUSTED_HOSTS':['localhost'],'SESSION_COOKIE_SECURE':True,
            'DEVELOPER_INVITE_CODE':'test-only-developer-invitation-code-12345'}
        self.app=create_app(self.config)
        self.engine=self.app.extensions['water_engine'];create_schema(self.engine)
        self.assertEqual(bootstrap_developer(self.engine,'demo_developer','demo-dev-test-01'),'created')
        self.client=self.app.test_client()
    def tearDown(self):
        self.engine.dispose();self.temp.cleanup()
    def get(self,path,client=None):
        return (client or self.client).get(path,base_url='https://localhost',buffered=True)
    def token(self,path='/login.html',client=None):
        return re.search(r'name="csrf_token" value="([^"]+)"',self.get(path,client).text).group(1)
    def post(self,path,form=None,token=True,client=None,csrf_path='/login.html'):
        c=client or self.client
        body=dict(form or {})
        if token: body['csrf_token']=self.token(csrf_path,c)
        return c.post(path,data=body,base_url='https://localhost')
    def auth(self,username,password,role,client=None):
        return self.post('/login',dict(username=username,password=password,role=role),client=client)
    def test_public_and_auth(self):
        for path in ['/','/user.html','/user_snapshot.js','/user.js','/user.css','/dashboard.css','/login.html','/healthz']:
            self.assertEqual(self.get(path).status_code,200,path)
        self.assertEqual(self.get('/farmer.html').status_code,303)
        self.assertEqual(self.get('/dashboard.html').status_code,303)
        for protected in ['/dashboard_snapshot.js','/farmer_snapshot.js','/reuse_snapshot.js','/gis_handoff/data/watersheds.geojson','/lake_upgrade/results/measured_training_v4.csv']:
            self.assertEqual(self.get(protected).status_code,403)
        for private in ['/production_app.py','/wsgi.py','/portal_state/accounts.sqlite3','/.gitignore','/requirements-deploy.txt']:
            self.assertEqual(self.get(private).status_code,404)
        self.assertEqual(self.post('/register',{'username':'field_user','password':'demo-field-123','role':'farmer'},token=False).status_code,403)
        self.assertIn('message=invite_invalid',self.post('/register',{'username':'unauthorized_dev','password':'demo-dev-test-02','role':'developer'}).location)
        result=self.post('/register',{'username':'field_user','password':'demo-field-123','role':'farmer'})
        self.assertIn('message=created',result.location)
        self.assertIn('message=exists',self.post('/register',{'username':'FIELD_USER','password':'demo-field-123','role':'farmer'}).location)
        self.assertIn('message=invalid',self.auth('field_user','wrong-password','farmer').location)
        success=self.auth('field_user','demo-field-123','farmer')
        self.assertEqual(success.location,'/farmer.html')
        cookie=next(x for x in success.headers.getlist('Set-Cookie') if x.startswith('water_session='))
        for flag in ['Secure','HttpOnly','SameSite=Strict']: self.assertIn(flag,cookie)
        for path in ['/farmer.html','/farmer.js','/farmer_snapshot.js','/irrigation_recommender.js','/irrigation_ui.js','/reuse_solver.js']:
            self.assertEqual(self.get(path).status_code,200,path)
        self.assertIn('https://api.open-meteo.com',self.get('/farmer.html').headers['Content-Security-Policy'])
        self.assertIn('geolocation=(self)',self.get('/farmer.html').headers['Permissions-Policy'])
        self.assertIn('geolocation=()',self.get('/user.html').headers['Permissions-Policy'])
        self.assertEqual(self.get('/dashboard_snapshot.js').status_code,403)
        self.assertEqual(self.get('/reuse_solver_v2.js').status_code,403)
        self.assertEqual(self.get('/lake_upgrade/results/measured_training_v4.csv').status_code,403)
        self.assertIn('message=forbidden',self.get('/dashboard.html').location)
        self.assertEqual(self.post('/logout',csrf_path='/farmer.html').location,'/index.html')
        self.assertEqual(self.get('/farmer.html').status_code,303)
        self.assertEqual(self.auth('demo_developer','demo-dev-test-01','developer').location,'/dashboard.html')
        for path in ['/dashboard.html','/dashboard_snapshot.js','/reuse_solver_v2.js','/reuse_snapshot.js','/gis_snapshot.js','/legacy_dashboard.html','/reuse_optimization/data/supplementary/pmksy_profiles.json','/gis_handoff/data/watersheds.geojson','/lake_upgrade/results/measured_training_v4.csv','/lake_upgrade/results/corridor_spatial_estimates.csv']:
            self.assertEqual(self.get(path).status_code,200,path)
        self.assertEqual(self.post('/logout',csrf_path='/dashboard.html').status_code,303)
    def test_developer_signup(self):
        form={'username':'new_dev','password':'demo-dev-test-02','role':'developer'}
        self.assertIn('message=invite_invalid',self.post('/register',form).location)
        with self.engine.connect() as conn:
            self.assertIsNone(conn.execute(select(users).where(users.c.username_key=='new_dev')).first())
        code=self.app.config['DEVELOPER_INVITE_CODE']
        self.app.config['DEVELOPER_INVITE_CODE']=''
        self.assertIn('message=invite_unconfigured',self.post('/register',dict(form,invite_code=code)).location)
        self.app.config['DEVELOPER_INVITE_CODE']=code
        self.assertEqual(self.post('/register',dict(form,invite_code=code),token=False).status_code,403)
        self.assertIn('message=created',self.post('/register',dict(form,invite_code=code)).location)
        self.assertEqual(self.auth('new_dev','demo-dev-test-02','developer').location,'/dashboard.html')
        self.assertEqual(self.get('/dashboard.html').status_code,200)
        self.assertEqual(self.get('/farmer.html').status_code,303)
        self.assertIn('geolocation=()',self.get('/dashboard.html').headers['Permissions-Policy'])
    def test_persistence_and_secrets(self):
        self.post('/register',{'username':'field_user','password':'demo-field-123','role':'farmer'})
        self.auth('field_user','demo-field-123','farmer')
        token=self.client.get_cookie('water_session',domain='localhost').value
        with self.engine.connect() as conn:
            user=conn.execute(select(users).where(users.c.username_key=='field_user')).mappings().one()
            stored=conn.execute(select(sessions)).mappings().one()
            self.assertNotEqual(user['password_hash'],'demo-field-123')
            self.assertNotEqual(stored['token_hash'],token)
        restarted=create_app(self.config)
        try:
            other=restarted.test_client()
            other.set_cookie('water_session',token,domain='localhost')
            self.assertEqual(self.get('/farmer.html',other).status_code,200)
            self.assertEqual(self.auth('field_user','demo-field-123','farmer',other).location,'/farmer.html')
            self.assertEqual(bootstrap_developer(restarted.extensions['water_engine'],'demo_developer','new-test-password'),'already_provisioned')
        finally: restarted.extensions['water_engine'].dispose()
    def test_invalid_host(self):
        self.assertEqual(self.client.get('/',base_url='https://example.invalid').status_code,400)
    def test_bootstrap_format_diagnostics(self):
        from sqlalchemy import create_engine
        engine=create_engine('sqlite:///:memory:')
        try:
            create_schema(engine)
            self.assertEqual(bootstrap_developer(engine,'a','short'),'invalid_username_and_password')
            self.assertEqual(bootstrap_developer(engine,'my name','valid-test-password'),'invalid_username')
            self.assertEqual(bootstrap_developer(engine,'example_admin','short'),'invalid_password')
            with engine.connect() as conn:
                self.assertIsNone(conn.execute(select(users)).first())
            self.assertEqual(bootstrap_developer(engine,'example_admin','valid-test-password'),'created')
        finally: engine.dispose()

if __name__=='__main__': unittest.main()
