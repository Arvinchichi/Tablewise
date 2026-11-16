import concurrent.futures
import datetime as dt
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import app

class SystemTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); app.DB=str(Path(self.tmp.name)/'test.db');app.init_db()
        self.customer={'id':1,'role':'customer'};self.manager={'id':2,'role':'manager'}
        self.start=(app.now()+dt.timedelta(days=2)).isoformat(timespec='minutes')
        self.data={'table_id':1,'restaurant_id':1,'start_at':self.start,'party_size':2,'duration':90}
    def tearDown(self): self.tmp.cleanup()
    def call(self,path,data=None,user=None,method=None):
        db=app.connect()
        try:return app.dispatch('/api/'+path,method or ('POST' if data else 'GET'),data or {},user or self.customer,db)
        finally:db.close()
    def test_overlap_and_adjacent(self):
        self.call('reservations',self.data)
        with self.assertRaises(Exception):self.call('reservations',self.data)
        later=dict(self.data,start_at=(dt.datetime.fromisoformat(self.start)+dt.timedelta(minutes=90)).isoformat(timespec='minutes'))
        self.call('reservations',later)
    def test_cancel_releases_table(self):
        rid=self.call('reservations',self.data)['id']; self.call('status',{'id':rid,'status':'cancelled'})
        self.call('reservations',self.data)
    def test_concurrent_bookings(self):
        def reserve(_):
            try:self.call('reservations',self.data);return True
            except Exception:return False
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool: results=list(pool.map(reserve,range(8)))
        self.assertEqual(sum(results),1)
    def test_capacity(self):
        with self.assertRaises(Exception):self.call('reservations',dict(self.data,party_size=3))
    def test_unauthorized_cancellation(self):
        rid=self.call('reservations',self.data)['id']
        with self.assertRaises(app.APIError) as ctx:self.call('status',{'id':rid,'status':'cancelled'},{'id':3,'role':'customer'})
        self.assertEqual(ctx.exception.status,403)
    def test_premature_attendance(self):
        rid=self.call('reservations',self.data)['id']
        with self.assertRaises(app.APIError):self.call('status',{'id':rid,'status':'no_show'},self.manager)
    def test_risk_and_privacy(self):
        self.call('reservations',self.data)
        d=self.call('dashboard',user=self.manager)
        self.assertEqual(d['flagged_customers'],1);self.assertEqual(d['flagged_ratio'],1)
        self.assertNotIn('user_id',d)
        with self.assertRaises(app.APIError):self.call('dashboard')
    def test_risk_cache_matches_history(self):
        with app.connect() as db:
            p=db.execute('SELECT * FROM risk_profiles WHERE user_id=1').fetchone()
            self.assertEqual((p['completed'],p['no_shows'],p['flagged']),(4,2,1))
    def test_past_time(self):
        with self.assertRaises(app.APIError):self.call('reservations',dict(self.data,start_at='2020-01-01T12:00'))
    def test_http_login_cookie_and_csrf(self):
        def request(path,data=None,cookie='',header=True):
            raw=json.dumps(data or {}).encode();env={'PATH_INFO':path,'REQUEST_METHOD':'POST' if data is not None else 'GET','wsgi.input':io.BytesIO(raw),'CONTENT_LENGTH':str(len(raw)),'HTTP_COOKIE':cookie}
            if header:env['HTTP_X_REQUESTED_WITH']='TableWise'
            got=[];body=b''.join(app.application(env,lambda s,h:got.extend([s,h])))
            return got,json.loads(body)
        got,_=request('/api/login',{'email':'customer@demo.test','password':'wrong'})
        self.assertTrue(got[0].startswith('401'))
        got,data=request('/api/login',{'email':'customer@demo.test','password':'Demo12345!'})
        self.assertEqual(data['user']['id'],1)
        cookie=dict(got[1])['Set-Cookie'].split(';')[0]
        _,data=request('/api/me',cookie=cookie);self.assertEqual(data['user']['id'],1)
        got,_=request('/api/logout',{},cookie,False);self.assertTrue(got[0].startswith('403'))
        request('/api/logout',{},cookie);_,data=request('/api/me',cookie=cookie);self.assertIsNone(data['user'])
    def test_attendance_atomic_and_final(self):
        with app.connect() as db:
            start=(app.now()-dt.timedelta(hours=3)).isoformat(timespec='minutes');end=(app.now()-dt.timedelta(hours=2)).isoformat(timespec='minutes')
            rid=db.execute('INSERT INTO reservations(user_id,table_id,start_at,end_at,party_size) VALUES(1,2,?,?,2)',(start,end)).lastrowid
        self.call('status',{'id':rid,'status':'attended'},self.manager)
        with app.connect() as db:self.assertEqual(db.execute('SELECT outcome FROM attendance_records WHERE reservation_id=?',(rid,)).fetchone()[0],'attended')
        with self.assertRaises(app.APIError):self.call('status',{'id':rid,'status':'no_show'},self.manager)

if __name__=='__main__':unittest.main()
