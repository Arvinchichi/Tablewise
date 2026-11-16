import concurrent.futures
import datetime as dt
from contextlib import closing
import io
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import app

class SystemTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); app.DB=str(Path(self.tmp.name)/'test.db');app.init_db()
        self.customer={'id':1,'role':'customer','restaurant_id':None}
        self.manager={'id':2,'role':'manager','restaurant_id':1}
        self.manager2={'id':4,'role':'manager','restaurant_id':1}
        self.manager3={'id':5,'role':'manager','restaurant_id':2}
        self.start=(app.now()+dt.timedelta(days=2)).isoformat(timespec='minutes')
        self.data={'table_id':1,'restaurant_id':1,'start_at':self.start,'party_size':2,'duration':90}
    def tearDown(self): self.tmp.cleanup()
    def call(self,path,data=None,user=None,method=None):
        db=app.connect()
        try:return app.dispatch('/api/'+path,method or ('POST' if data else 'GET'),data or {},user or self.customer,db)
        finally:db.close()
    def past_booking(self,table_id,user_id=1):
        with closing(app.connect()) as db:
            start=(app.now()-dt.timedelta(hours=3)).isoformat(timespec='minutes');end=(app.now()-dt.timedelta(hours=2)).isoformat(timespec='minutes')
            return db.execute('INSERT INTO reservations(user_id,table_id,start_at,end_at,party_size) VALUES(?,?,?,?,2)',(user_id,table_id,start,end)).lastrowid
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
        with self.assertRaises(app.APIError) as ctx:self.call('status',{'id':rid,'status':'cancelled'},{'id':3,'role':'customer','restaurant_id':None})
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
        with closing(app.connect()) as db:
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
        rid=self.past_booking(2)
        self.call('status',{'id':rid,'status':'attended'},self.manager)
        with closing(app.connect()) as db:self.assertEqual(db.execute('SELECT outcome FROM attendance_records WHERE reservation_id=?',(rid,)).fetchone()[0],'attended')
        with self.assertRaises(app.APIError):self.call('status',{'id':rid,'status':'no_show'},self.manager)
    def test_manager_sees_only_own_restaurant(self):
        d=self.call('restaurants',user=self.manager)
        self.assertEqual([r['id'] for r in d['restaurants']],[1])
        self.assertEqual(d['restaurants'][0]['managers'],['Jamie Wong','Robin Chan'])
        self.assertEqual([r['id'] for r in self.call('restaurants',user=self.manager3)['restaurants']],[2])
        d=self.call('restaurants',user=self.customer)
        self.assertEqual(len(d['restaurants']),3)
        self.assertNotIn('managers',d['restaurants'][0])
    def test_dashboard_and_ledger_scoped(self):
        self.call('reservations',dict(self.data,table_id=7))
        self.assertEqual(self.call('dashboard',user=self.manager)['bookings'],2)
        self.assertEqual(self.call('dashboard',user=self.manager3)['bookings'],2)
        rows=self.call('reservations',user=self.manager)['reservations']
        self.assertEqual({r['restaurant'] for r in rows},{'Jade & Juniper'})
        self.assertEqual(len(rows),6)
        other=self.call('reservations',user=self.manager3)['reservations']
        self.assertEqual(len(other),2)
        self.assertEqual({r['restaurant'] for r in other},{'Ember Kitchen'})
    def test_manager_overview_payload(self):
        d=self.call('dashboard',user=self.manager)
        self.assertEqual(d['restaurant'],{'id':1,'name':'Jade & Juniper'})
        self.assertEqual(d['managers'],['Jamie Wong','Robin Chan'])
        self.assertEqual([t['label'] for t in d['tables']],['T01','T02','T03','T04','T05','T06'])
        self.assertEqual((d['bookings'],d['guests'],d['flagged_customers']),(2,6,1))
        self.assertNotIn('user_id',d)
    def test_manager_reservation_filters(self):
        upcoming=self.call('reservations',{'scope':'upcoming'},self.manager,method='GET')['reservations']
        self.assertEqual(len(upcoming),2)
        self.assertEqual(upcoming,[r for r in sorted(upcoming,key=lambda r:r['start_at'])])
        self.assertEqual(len(self.call('reservations',{'scope':'past'},self.manager,method='GET')['reservations']),4)
        self.assertEqual(self.call('reservations',{'status':'cancelled'},self.manager,method='GET')['reservations'],[])
        self.assertEqual([r['label'] for r in self.call('reservations',{'table_id':2},self.manager,method='GET')['reservations']],['T02'])
        self.assertEqual(self.call('reservations',{'table_id':7},self.manager,method='GET')['reservations'],[])
        everything=self.call('reservations',{},self.manager,method='GET')['reservations']
        self.assertEqual(len(everything),6)
        self.assertEqual([r['status'] for r in everything[:2]],['booked','booked'])
        with self.assertRaises(app.APIError) as ctx:self.call('reservations',{'scope':'bogus'},self.manager,method='GET')
        self.assertEqual(ctx.exception.status,400)
        with self.assertRaises(app.APIError) as ctx:self.call('reservations',{'status':'bogus'},self.manager,method='GET')
        self.assertEqual(ctx.exception.status,400)
    def test_manager_cannot_operate_other_restaurant(self):
        rid=self.past_booking(7)
        with self.assertRaises(app.APIError) as ctx:self.call('status',{'id':rid,'status':'attended'},self.manager)
        self.assertEqual(ctx.exception.status,403)
        future=self.call('reservations',dict(self.data,table_id=7))['id']
        with self.assertRaises(app.APIError):self.call('status',{'id':future,'status':'cancelled'},self.manager)
        self.call('status',{'id':rid,'status':'attended'},self.manager3)
    def test_two_managers_share_restaurant(self):
        rid=self.call('reservations',self.data)['id']
        mine={r['id'] for r in self.call('reservations',user=self.manager)['reservations']}
        theirs={r['id'] for r in self.call('reservations',user=self.manager2)['reservations']}
        self.assertIn(rid,mine);self.assertEqual(mine,theirs)
        self.call('status',{'id':rid,'status':'cancelled'},self.manager2)
        self.call('reservations',self.data)
    def test_table_creation_scoped(self):
        self.call('tables',{'label':'T99','capacity':4},self.manager)
        with closing(app.connect()) as db:row=db.execute('SELECT restaurant_id FROM dining_tables WHERE label=?',('T99',)).fetchone()
        self.assertEqual(row[0],1)
        with self.assertRaises(app.APIError) as ctx:self.call('tables',{'label':'T98','capacity':4,'restaurant_id':2},self.manager)
        self.assertEqual(ctx.exception.status,403)
        with self.assertRaises(app.APIError):self.call('tables',{'label':'T97','capacity':4},self.customer)
    def test_availability_scoped_for_manager(self):
        q={'restaurant_id':1,'start_at':self.start,'duration':90,'party_size':2}
        self.assertTrue(self.call('availability',q,self.manager)['tables'])
        with self.assertRaises(app.APIError) as ctx:self.call('availability',dict(q,restaurant_id=2),self.manager)
        self.assertEqual(ctx.exception.status,403)
        self.assertTrue(self.call('availability',dict(q,restaurant_id=2),self.customer)['tables'])
    def test_schema_enforces_single_restaurant(self):
        with closing(app.connect()) as db:
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("INSERT INTO users(email,name,password,role) VALUES('m4@demo.test','No Store','x','manager')")
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("INSERT INTO users(email,name,password,role,restaurant_id) VALUES('c4@demo.test','With Store','x','customer',1)")

if __name__=='__main__':unittest.main()
