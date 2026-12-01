import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
"""Test role and login routes directly; no network/socket access or real accounts required."""
import io, os, tempfile, unittest, urllib.parse
from unittest.mock import patch
from pathlib import Path
from types import SimpleNamespace
from portal_server import Accounts, PortalHandler, access_for, can_access

class PortalTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.a=Accounts(Path(self.temp.name)/'test.sqlite3')
        self.a.create('sample_farmer','sample-password-1','farmer'); self.a.create('sample_dev','sample-password-2','developer')
    def tearDown(self): self.temp.cleanup()
    def request(self,path,role=None,form=None):
        h=PortalHandler.__new__(PortalHandler); h.server=SimpleNamespace(accounts=self.a,server_port=8000);h.path=path;h.command='GET' if form is None else 'POST';h.headers={'Host':'127.0.0.1:8000'};h.client_address=('127.0.0.1',1234)
        if role:h.headers['Cookie']='water_session='+self.a.issue({'username':'sample','role':role})
        result=[];h.reply=lambda status,body,ctype='text/plain':result.append((status,body));h.redirect=lambda url,cookie=None:result.append((303,url,cookie))
        if form is not None:
            raw=urllib.parse.urlencode(form).encode();h.headers.update({'Content-Type':'application/x-www-form-urlencoded','Content-Length':str(len(raw))});h.rfile=io.BytesIO(raw);h.do_POST()
        else:h.route_file()
        return result[0]
    def test_access(self):
        self.assertEqual(self.request('/index.html')[0],200)
        for role in (None,'farmer','developer'):
            for path in ('/user.html','/user.js','/user.css','/user_snapshot.js','/dashboard.css'):
                self.assertEqual(self.request(path,role)[0],200)
        self.assertEqual(self.request('/gis_snapshot.js')[0],403)
        self.assertEqual(self.request('/reuse_snapshot.js')[0],403)
        self.assertEqual(self.request('/farmer_snapshot.js')[0],403)
        self.assertEqual(self.request('/dashboard_snapshot.js')[0],403)
        self.assertEqual(self.request('/reuse_optimization/data/esa_worldcover_2021_corridor.tif')[0],403)
        self.assertEqual(self.request('/dashboard.html')[0],303)
        self.assertEqual(self.request('/dashboard_snapshot.js','farmer')[0],403)
        self.assertEqual(self.request('/dashboard.html','farmer')[0],303)
        self.assertEqual(self.request('/farmer.html','farmer')[0],200)
        self.assertEqual(self.request('/farmer_snapshot.js','farmer')[0],200)
        self.assertEqual(self.request('/dashboard.html','developer')[0],200)
        self.assertEqual(self.request('/gis_snapshot.js','developer')[0],200)
        self.assertEqual(self.request('/reuse_snapshot.js','developer')[0],200)
        self.assertEqual(self.request('/reuse_solver_v2.js','developer')[0],200)
        self.assertEqual(self.request('/reuse_solver_v2.js','farmer')[0],403)
        self.assertEqual(self.request('/reuse_snapshot.js','farmer')[0],403)
        self.assertEqual(self.request('/farmer_reuse_snapshot.js','farmer')[0],200)
        self.assertEqual(self.request('/irrigation_recommender.js','farmer')[0],200)
        self.assertEqual(self.request('/irrigation_ui.js','farmer')[0],200)
        self.assertEqual(self.request('/irrigation_recommender.js')[0],403)
        self.assertEqual(self.request('/reuse_optimization/data/esa_worldcover_2021_corridor.tif','developer')[0],200)
        self.assertEqual(self.request('/gis_handoff/gis/watershed_ahp_summary.csv','developer')[0],200)
        self.assertIsNone(access_for('portal_state/accounts.sqlite3'))
        self.assertFalse(can_access('developer','farmer'))
    def test_auth(self):
        self.assertIsNone(self.a.verify('sample_farmer','sample-password-1','developer'))
        self.assertIsNone(self.a.verify('sample_dev','bad-password-000','developer'))
        valid=self.request('/login',form={'username':'sample_farmer','password':'sample-password-1','role':'farmer'})
        self.assertEqual(valid[1],'/farmer.html');self.assertIn('HttpOnly',valid[2]);self.assertIn('SameSite=Strict',valid[2]);self.assertNotIn('sample-password',valid[2])
        valid=self.request('/login',form={'username':'sample_dev','password':'sample-password-2','role':'developer'});self.assertEqual(valid[1],'/dashboard.html')
        with patch.dict(os.environ,{'DEVELOPER_INVITE_CODE':''}):
            forbidden=self.request('/register',form={'username':'test_new','password':'test-password-01','role':'developer'});self.assertIn('invite_unconfigured',forbidden[1]);self.assertIsNone(self.a.verify('test_new','test-password-01','developer'))
        result=self.request('/register',form={'username':'test_new','password':'test-password-01','role':'farmer'});self.assertIn('created',result[1]);self.assertEqual(self.a.verify('test_new','test-password-01','farmer')['role'],'farmer')
        token=self.a.issue({'role':'farmer'});self.assertEqual(self.a.principal(token)['role'],'farmer');self.a.revoke(token);self.assertIsNone(self.a.principal(token))

    def test_developer_signup(self):
        code='test-only-developer-invitation-code-12345'
        form={'username':'new_dev','password':'test-password-01','role':'developer'}
        with patch.dict(os.environ,{'DEVELOPER_INVITE_CODE':code}):
            self.assertIn('invite_invalid',self.request('/register',form=form)[1])
            self.assertIsNone(self.a.verify('new_dev','test-password-01','developer'))
            self.assertIn('created',self.request('/register',form=dict(form,invite_code=code))[1])
            self.assertEqual(self.request('/login',form=form)[1],'/dashboard.html')

if __name__=='__main__': unittest.main()
