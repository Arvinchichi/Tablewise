"""TableWise: dependency-free WSGI application. All stored timestamps are UTC."""
import datetime as dt
import hashlib
import hmac
import json
import os
from pathlib import Path
import secrets
import sqlite3
from http.cookies import SimpleCookie
from wsgiref.simple_server import make_server, WSGIServer
from socketserver import ThreadingMixIn

ROOT = Path(__file__).parent
DB = os.environ.get('DATABASE_PATH', str(ROOT / 'restaurant.db'))
SCHEMA_VERSION = 2  # Bumped when users.restaurant_id replaced restaurants.manager_id.
SESSIONS = {}  # Single-process demo sessions; restart requires login again.

def now():
    return dt.datetime.now(dt.timezone.utc).replace(tzinfo=None, microsecond=0)

def connect():
    db = sqlite3.connect(DB, timeout=15, isolation_level=None)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA foreign_keys=ON')
    db.execute('PRAGMA busy_timeout=15000')
    return db

def password(value, salt=None):
    salt = salt or secrets.token_hex(16)
    return salt + ':' + hashlib.pbkdf2_hmac('sha256', value.encode(), salt.encode(), 200000).hex()

def refresh_risk(db, uid):
    # Most recent 20 completed bookings, across restaurants. Cancellations excluded.
    row = db.execute("SELECT COUNT(*) n,COALESCE(SUM(status='no_show'),0) s FROM (SELECT status FROM reservations WHERE user_id=? AND status IN ('attended','no_show') ORDER BY start_at DESC,id DESC LIMIT 20)", (uid,)).fetchone()
    n, s = row['n'], row['s']
    db.execute('INSERT OR REPLACE INTO risk_profiles VALUES(?,?,?,?,?)', (uid,n,s,int(n>=3 and s/n>=.3),now().isoformat(timespec='minutes')))

def init_db():
    db=connect()
    try:
        db.execute('PRAGMA journal_mode=WAL')
        db.executescript((ROOT/'schema.sql').read_text())
        db.execute('BEGIN IMMEDIATE')
        restaurants={}
        for name,cuisine,location in [('Jade & Juniper','Modern Chinese','Central'),('Ember Kitchen','Contemporary Grill','Kowloon'),('Sora Dining','Japanese','Wan Chai')]:
            restaurants[name]=db.execute('INSERT INTO restaurants(name,cuisine,location) VALUES(?,?,?)',(name,cuisine,location)).lastrowid
        # Jade & Juniper has two managers, Ember Kitchen one, Sora Dining none (a store without a manager).
        accounts=[('customer@demo.test','Alex Chen','customer',None),
                  ('manager@demo.test','Jamie Wong','manager',restaurants['Jade & Juniper']),
                  ('other@demo.test','Taylor Lee','customer',None),
                  ('manager2@demo.test','Robin Chan','manager',restaurants['Jade & Juniper']),
                  ('manager3@demo.test','Sam Patel','manager',restaurants['Ember Kitchen'])]
        for email,name,role,rid in accounts:
            db.execute('INSERT INTO users(email,name,password,role,restaurant_id) VALUES(?,?,?,?,?)',(email,name,password('Demo12345!'),role,rid))
        for rid in restaurants.values():
            for i,cap in enumerate([2,2,4,4,6,8],1):
                db.execute('INSERT INTO dining_tables(restaurant_id,label,capacity) VALUES(?,?,?)',(rid,f'T{i:02}',cap))
        # Seed completed history to make risk calculation demonstrable.
        for i,status in enumerate(['no_show','attended','no_show','attended']):
            start=(now()-dt.timedelta(days=i+1)).replace(hour=12,minute=0)
            res=db.execute('INSERT INTO reservations(user_id,table_id,start_at,end_at,party_size,status) VALUES(1,1,?,?,2,?)',(start.isoformat(timespec='minutes'),(start+dt.timedelta(hours=1)).isoformat(timespec='minutes'),status)).lastrowid
            db.execute('INSERT INTO attendance_records VALUES(?,?,2,?)',(res,status,now().isoformat(timespec='minutes')))
        # Upcoming bookings give each manager dashboard something to act on.
        for table_id,party,user_id,days,hour,minute in [(2,2,1,1,18,0),(5,4,1,2,19,30),(9,3,3,1,20,0)]:
            start=(now()+dt.timedelta(days=days)).replace(hour=hour,minute=minute)
            db.execute('INSERT INTO reservations(user_id,table_id,start_at,end_at,party_size) VALUES(?,?,?,?,?)',(user_id,table_id,start.isoformat(timespec='minutes'),(start+dt.timedelta(minutes=90)).isoformat(timespec='minutes'),party))
        refresh_risk(db,1)
        db.commit()
    finally:
        db.close()

class APIError(Exception):
    def __init__(self, status, message): self.status,self.message=status,message

def require(condition, status, message):
    if not condition: raise APIError(status,message)

def interval(data):
    try:
        start=dt.datetime.fromisoformat(data['start_at'])
        if start.tzinfo: start=start.astimezone(dt.timezone.utc).replace(tzinfo=None)
        minutes=int(data.get('duration',90)); party=int(data.get('party_size',2))
        require(minutes in (60,90,120) and 1<=party<=20,400,'Invalid duration or party size')
        require(start>now(),400,'Choose a future time')
        return start.isoformat(timespec='minutes'),(start+dt.timedelta(minutes=minutes)).isoformat(timespec='minutes'),party
    except (KeyError,ValueError,TypeError): raise APIError(400,'Invalid booking details')

def dispatch(path, method, data, user, db):
    if path=='/api/me': return {'user':user}
    require(user,401,'Please sign in')
    uid=user['id']; manager=user['role']=='manager'; restaurant=user.get('restaurant_id')
    if path=='/api/restaurants':
        like=tuple(['%'+str(data.get('q',''))+'%']*3)
        if manager:
            # Managers only ever see the single restaurant they belong to.
            require(restaurant,403,'No restaurant assigned')
            rows=[dict(r) for r in db.execute('SELECT * FROM restaurants WHERE id=? AND (name LIKE ? OR cuisine LIKE ? OR location LIKE ?)',(restaurant,)+like)]
            team=[r['name'] for r in db.execute('SELECT name FROM users WHERE restaurant_id=? ORDER BY name',(restaurant,))]
            for row in rows: row['managers']=team
        else:
            rows=[dict(r) for r in db.execute('SELECT * FROM restaurants WHERE name LIKE ? OR cuisine LIKE ? OR location LIKE ?',like)]
        return {'restaurants':rows}
    if path=='/api/tables' and method=='POST':
        require(manager,403,'Manager access required')
        require(restaurant,403,'No restaurant assigned')
        # The restaurant comes from the session; a mismatching client value is rejected.
        require(int(data.get('restaurant_id',restaurant))==restaurant,403,'Restaurant access denied')
        cap=int(data['capacity']); label=str(data['label']).strip()
        require(1<=cap<=20 and 1<=len(label)<=30,400,'Invalid table details')
        db.execute('INSERT INTO dining_tables(restaurant_id,label,capacity) VALUES(?,?,?)',(restaurant,label,cap))
        return {'ok':True}
    if path=='/api/availability':
        start,end,party=interval(data)
        requested=int(data['restaurant_id'])
        if manager: require(restaurant and requested==restaurant,403,'Restaurant access denied')
        rows=db.execute("SELECT t.* FROM dining_tables t WHERE restaurant_id=? AND capacity>=? AND NOT EXISTS(SELECT 1 FROM reservations r WHERE r.table_id=t.id AND r.status!='cancelled' AND r.start_at<? AND r.end_at>?) ORDER BY capacity,id",(requested,party,end,start))
        return {'tables':[dict(r) for r in rows]}
    if path=='/api/reservations' and method=='POST':
        require(not manager,403,'Use a customer account to book')
        start,end,party=interval(data)
        db.execute('BEGIN IMMEDIATE')
        table=int(data['table_id'])
        require(db.execute('SELECT 1 FROM dining_tables WHERE id=?',(table,)).fetchone(),404,'Table not found')
        rid=db.execute('INSERT INTO reservations(user_id,table_id,start_at,end_at,party_size) VALUES(?,?,?,?,?)',(uid,table,start,end,party)).lastrowid
        db.commit()
        return {'id':rid}
    if path=='/api/reservations' and method=='GET':
        require(not manager or restaurant,403,'No restaurant assigned')
        clauses=[]; args=[]; order='r.start_at DESC'
        if manager:
            scope=str(data.get('scope') or 'all')
            require(scope in ('all','upcoming','past'),400,'Invalid scope')
            status=str(data.get('status') or '')
            require(not status or status in ('booked','attended','no_show','cancelled'),400,'Invalid status')
            clauses.append('s.id=?'); args.append(restaurant)
            if data.get('table_id'):
                clauses.append('t.id=?'); args.append(int(data['table_id']))
            now_text=now().isoformat(timespec='minutes')
            if scope=='upcoming': clauses.append('r.start_at>=?'); args.append(now_text)
            elif scope=='past': clauses.append('r.start_at<?'); args.append(now_text)
            if status: clauses.append('r.status=?'); args.append(status)
            if scope=='upcoming': order='r.start_at ASC'
            elif scope=='all':
                # Upcoming first (soonest at the top), then history newest first.
                order='(r.start_at<?) ASC, CASE WHEN r.start_at>=? THEN r.start_at END ASC, r.start_at DESC'
                args.extend([now_text,now_text])
        else:
            clauses.append('r.user_id=?'); args.append(uid)
        rows=db.execute('SELECT r.*,s.name restaurant,t.label,t.capacity FROM reservations r JOIN dining_tables t ON t.id=r.table_id JOIN restaurants s ON s.id=t.restaurant_id WHERE '+' AND '.join(clauses)+' ORDER BY '+order+' LIMIT 200',args)
        return {'reservations':[dict(r) for r in rows]}
    if path=='/api/status' and method=='POST':
        db.execute('BEGIN IMMEDIATE')
        row=db.execute('SELECT r.*,s.id restaurant_id FROM reservations r JOIN dining_tables t ON t.id=r.table_id JOIN restaurants s ON s.id=t.restaurant_id WHERE r.id=?',(int(data['id']),)).fetchone()
        require(row,404,'Reservation not found')
        status=data['status']
        require(row['status']=='booked',409,'Reservation already finalized')
        if status=='cancelled':
            require(row['user_id']==uid or (manager and row['restaurant_id']==restaurant),403,'Access denied')
            require(row['start_at']>now().isoformat(timespec='minutes'),409,'Booking has already started')
        else:
            require(manager and row['restaurant_id']==restaurant,403,'Manager access required')
            require(status in ('attended','no_show'),400,'Invalid attendance status')
            cutoff=row['end_at'] if status=='no_show' else row['start_at']
            require(cutoff<=now().isoformat(timespec='minutes'),409,'Too early to record this outcome')
            db.execute('INSERT INTO attendance_records VALUES(?,?,?,?)',(row['id'],status,uid,now().isoformat(timespec='minutes')))
        db.execute('UPDATE reservations SET status=? WHERE id=?',(status,row['id']))
        refresh_risk(db,row['user_id']); db.commit()
        return {'ok':True}
    if path=='/api/dashboard':
        require(manager,403,'Manager access required')
        require(restaurant,403,'No restaurant assigned')
        row=db.execute("SELECT COUNT(*) bookings,COALESCE(SUM(r.party_size),0) guests,COALESCE(SUM(COALESCE(p.flagged,0)),0) flagged FROM reservations r JOIN dining_tables t ON t.id=r.table_id JOIN restaurants s ON s.id=t.restaurant_id LEFT JOIN risk_profiles p ON p.user_id=r.user_id WHERE s.id=? AND r.status='booked' AND r.start_at>=?",(restaurant,now().isoformat(timespec='minutes'))).fetchone()
        result=dict(row)
        # Distinct people: avoid counting repeated bookings as separate customers.
        people=db.execute("SELECT COUNT(DISTINCT r.user_id) customers,COUNT(DISTINCT CASE WHEN p.flagged=1 THEN r.user_id END) flagged_customers FROM reservations r JOIN dining_tables t ON t.id=r.table_id JOIN restaurants s ON s.id=t.restaurant_id LEFT JOIN risk_profiles p ON p.user_id=r.user_id WHERE s.id=? AND r.status='booked' AND r.start_at>=?",(restaurant,now().isoformat(timespec='minutes'))).fetchone()
        result.update(dict(people)); result['flagged_ratio']=result['flagged_customers']/result['customers'] if result['customers'] else 0
        result['restaurant']=dict(db.execute('SELECT id,name FROM restaurants WHERE id=?',(restaurant,)).fetchone())
        result['managers']=[r['name'] for r in db.execute('SELECT name FROM users WHERE restaurant_id=? ORDER BY name',(restaurant,))]
        result['tables']=[dict(r) for r in db.execute('SELECT id,label,capacity FROM dining_tables WHERE restaurant_id=? ORDER BY label',(restaurant,))]
        return result
    raise APIError(404,'Endpoint not found')

def application(env,start_response):
    from urllib.parse import parse_qs
    headers=[('Content-Type','application/json; charset=utf-8'),('Cache-Control','no-store'),('X-Content-Type-Options','nosniff')]
    status=200
    db=None
    try:
        path=env['PATH_INFO']; method=env['REQUEST_METHOD']
        if not path.startswith('/api/'):
            require(method=='GET',405,'Method not allowed')
            files={'/':('index.html','text/html'),'/app.js':('app.js','text/javascript'),'/style.css':('style.css','text/css')}
            require(path in files,404,'Not found')
            name,mime=files[path]; body=(ROOT/'static'/name).read_bytes()
            start_response('200 OK',[('Content-Type',mime+'; charset=utf-8'),('X-Content-Type-Options','nosniff')]); return [body]
        require(method in ('GET','POST'),405,'Method not allowed')
        if method=='POST':
            require(env.get('HTTP_X_REQUESTED_WITH')=='TableWise',403,'Missing request header')
            size=int(env.get('CONTENT_LENGTH') or 0); require(size<=16384,413,'Request too large')
            data=json.loads(env['wsgi.input'].read(size) or b'{}'); require(isinstance(data,dict),400,'Expected JSON object')
        else: data={k:v[0] for k,v in parse_qs(env.get('QUERY_STRING','')).items()}
        cookies=SimpleCookie(); cookies.load(env.get('HTTP_COOKIE',''))
        token=cookies.get('session'); token=token.value if token else ''
        session=SESSIONS.get(token)
        user=session['user'] if session and session['expires']>now() else None
        db=connect()
        if path=='/api/login' and method=='POST':
            row=db.execute('SELECT u.*,r.name restaurant_name FROM users u LEFT JOIN restaurants r ON r.id=u.restaurant_id WHERE u.email=?',(str(data.get('email','')).lower().strip(),)).fetchone()
            candidate=password(str(data.get('password','')),row['password'].split(':')[0]) if row else password(str(data.get('password','')))
            require(row and hmac.compare_digest(candidate,row['password']),401,'Invalid email or password')
            user={k:row[k] for k in ('id','name','email','role','restaurant_id','restaurant_name')}; token=secrets.token_urlsafe(32)
            SESSIONS[token]={'user':user,'expires':now()+dt.timedelta(hours=8)}
            headers.append(('Set-Cookie',f'session={token}; HttpOnly; SameSite=Strict; Path=/; Max-Age=28800'))
            result={'user':user}
        elif path=='/api/logout' and method=='POST':
            SESSIONS.pop(token,None); headers.append(('Set-Cookie','session=; HttpOnly; SameSite=Strict; Path=/; Max-Age=0')); result={'ok':True}
        else: result=dispatch(path,method,data,user,db)
        body=json.dumps(result).encode()
    except APIError as exc:
        status=exc.status; body=json.dumps({'error':exc.message}).encode()
    except sqlite3.IntegrityError as exc:
        status=409; body=json.dumps({'error':str(exc)}).encode()
    except (ValueError,KeyError,TypeError,json.JSONDecodeError):
        status=400; body=b'{"error":"Invalid request"}'
    except Exception:
        import traceback; traceback.print_exc(); status=500; body=b'{"error":"Internal server error"}'
    finally:
        if db is not None: db.close() # rolls back any incomplete transaction
    from http import HTTPStatus
    start_response(f'{status} {HTTPStatus(status).phrase}',headers); return [body]

class ThreadedServer(ThreadingMixIn,WSGIServer):
    daemon_threads=True

if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(); parser.add_argument('--init',action='store_true'); parser.add_argument('--port',type=int,default=8000); args=parser.parse_args()
    if args.init:
        if Path(DB).exists(): raise SystemExit('Database exists; move it before reinitializing.')
        init_db(); print('Demo database initialized.')
    else:
        if not Path(DB).exists(): raise SystemExit('Run python app.py --init first.')
        check=connect()
        try: version=check.execute('PRAGMA user_version').fetchone()[0]
        finally: check.close()
        if version!=SCHEMA_VERSION: raise SystemExit(f'Database schema is version {version}, expected {SCHEMA_VERSION}. Delete restaurant.db (and any -wal/-shm files) and run python app.py --init again.')
        with make_server('127.0.0.1',args.port,application,server_class=ThreadedServer) as server:
            print(f'TableWise: http://127.0.0.1:{args.port}',flush=True); server.serve_forever()
