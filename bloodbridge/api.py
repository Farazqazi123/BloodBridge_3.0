"""REST API, role-based access, opaque bearer sessions and UI delivery."""
import sqlite3
import asyncio
from contextlib import suppress
from contextlib import asynccontextmanager
from datetime import datetime,timedelta,timezone
from fastapi import FastAPI, Depends, HTTPException
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from .config import ROOT
from . import config
from .database import db,init_db,now
from .security import hash_password,verify_password,new_token,token_hash
from .models import Login,Register,Profile,RequestCreate,Verification,DonorResponse,Receipt,Active,HospitalCreate,EmailInput,TokenInput,ResetInput
from .mail import queue_email, delivery_worker
from . import services as svc
from .scraper import fetch_resources
from .realtime import expiry_worker, notifications_socket, notification_counts, run_due_maintenance
from .limits import limiter

@asynccontextmanager
async def lifespan(app):
    config.validate_runtime()
    await asyncio.to_thread(init_db)
    workers = []
    if not config.SERVERLESS:
        workers.append(asyncio.create_task(expiry_worker()))
        if config.EMAIL_ENABLED: workers.append(asyncio.create_task(delivery_worker()))
    try:
        yield
    finally:
        for worker in workers: worker.cancel()
        for worker in workers:
            with suppress(asyncio.CancelledError): await worker

app=FastAPI(title='BloodBridge REST API',version='3.0.0',lifespan=lifespan,description='Hospital-reviewed blood request coordination. Not an emergency service or medical compatibility tool.')
bearer=HTTPBearer(auto_error=False)

@app.middleware('http')
async def security_headers(request, call_next):
    limits={'/api/login':(20,60),'/api/register':(15,60),'/api/email/resend':(5,300),'/api/password/forgot':(5,300),'/api/password/reset':(10,300)}
    path=request.url.path
    if request.method=='POST' and path in limits:
        ip=request.client.host if request.client else 'unknown'
        if not limiter.allow((path,ip),*limits[path]):
            return JSONResponse(status_code=429,content={'detail':'Too many attempts. Try again shortly.'})
    if config.SERVERLESS and path.startswith('/api/'):
        try:
            await asyncio.to_thread(run_due_maintenance)
        except Exception:
            # No credentials, SQL parameters or raw connection errors in the response.
            return JSONResponse(status_code=503, content={'detail':'Database temporarily unavailable. Retry shortly.'},
                                headers={'Cache-Control':'no-store'})
    response = await call_next(request)
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['Referrer-Policy'] = 'strict-origin-when-cross-origin'
    response.headers['X-Frame-Options'] = 'DENY'
    if request.url.path.startswith('/api/'):
        response.headers['Cache-Control'] = 'no-store'
    return response

app.mount('/static',StaticFiles(directory=ROOT/'static'),name='static')

@app.exception_handler(sqlite3.OperationalError)
async def database_error(request,exc):
    return JSONResponse(status_code=503,content={'detail':'Database temporarily unavailable. Retry shortly.'})

# PostgreSQL is optional on Windows, installed in the Vercel deployment.
try:
    from psycopg import OperationalError as PostgresUnavailable
except ImportError:
    pass
else:
    app.add_exception_handler(PostgresUnavailable, database_error)

@app.get('/',include_in_schema=False)
def home(): return FileResponse(ROOT/'static'/'index.html')

@app.get('/favicon.ico',include_in_schema=False)
def favicon(): return FileResponse(ROOT/'static'/'favicon.svg',media_type='image/svg+xml')

@app.get('/api/health')
def health(): return {'status':'ok','version':'3.0','email_enabled':config.EMAIL_ENABLED,'email_required':config.REQUIRE_EMAIL,'database':'postgresql' if config.DATABASE_URL else 'sqlite','serverless':config.SERVERLESS,'notification_transport':'poll' if config.SERVERLESS else 'websocket'}


def public_user(row, private=False):
    result = {k:row[k] for k in ('id','name','role','city','blood_group','available','last_donation','active','email_verified')}
    if private:
        result.update({k:row[k] for k in ('email','latitude','longitude')})
    return result

def issue_email_token(conn, user, purpose):
    token = new_token()
    expires = (datetime.now(timezone.utc)+timedelta(hours=1 if purpose=='reset' else 24)).isoformat(timespec='seconds')
    conn.execute('DELETE FROM email_tokens WHERE user_id=? AND purpose=?',(user['id'],purpose))
    conn.execute('INSERT INTO email_tokens VALUES(?,?,?,?)',(token_hash(token),user['id'],purpose,expires))
    queue_email(conn,user['email'],'BloodBridge: '+('verify your email' if purpose=='verify' else 'reset your password'),
                f'Open {config.BASE_URL}/#{purpose}={token} to continue. Ignore if you did not request this.')

def redeem_token(conn, token, purpose):
    row=conn.execute('SELECT * FROM email_tokens WHERE token_hash=? AND purpose=? AND expires_at>?',(token_hash(token),purpose,now())).fetchone()
    if not row: raise HTTPException(400,'This link is invalid or expired.')
    conn.execute('DELETE FROM email_tokens WHERE token_hash=?',(token_hash(token),))
    return row['user_id']



def current_user(credentials: HTTPAuthorizationCredentials | None=Depends(bearer)):
    if not credentials: raise HTTPException(401,'Sign in first.')
    with db() as conn:
        row=conn.execute('''SELECT u.* FROM sessions s JOIN users u ON u.id=s.user_id
        WHERE s.token_hash=? AND s.expires_at>? AND u.active=1''',(token_hash(credentials.credentials),now())).fetchone()
        if not row: raise HTTPException(401,'Session expired or invalid.')
        if config.REQUIRE_EMAIL and not row['email_verified']: raise HTTPException(403,'Verify your email first.')
        return dict(row)

@app.post('/api/register',status_code=201)
def register(data:Register):
    password = hash_password(data.password)
    with db() as conn:
        if conn.execute('SELECT id FROM users WHERE email=?',(data.email,)).fetchone():
            raise HTTPException(409,'Account already exists.')
        conn.execute('INSERT INTO users(name,email,password,role,city,blood_group) VALUES(?,?,?,?,?,?)',
            (data.name,data.email,password,data.role,data.city,data.blood_group if data.role=='donor' else None))
        if config.EMAIL_ENABLED:
            issue_email_token(conn,conn.execute('SELECT id,email FROM users WHERE email=?',(data.email,)).fetchone(),'verify')
    return {'message':'Account created. '+('Check your email for a verification link.' if config.EMAIL_ENABLED else 'Sign in to continue. Email verification is not configured.')}

@app.post('/api/email/resend')
def resend_email(data:EmailInput):
    if not config.EMAIL_ENABLED: raise HTTPException(503,'Email is not configured.')
    with db() as conn:
        row=conn.execute('SELECT id,email,email_verified FROM users WHERE email=? AND active=1',(data.email.lower(),)).fetchone()
        if row and not row['email_verified']: issue_email_token(conn,row,'verify')
    return {'message':'If the account needs verification, a link has been queued.'}

@app.post('/api/email/verify')
def verify_email(data:TokenInput):
    with db() as conn:
        uid=redeem_token(conn,data.token,'verify')
        conn.execute('UPDATE users SET email_verified=1 WHERE id=?',(uid,))
    return {'message':'Email verified. Sign in to continue.'}

@app.post('/api/password/forgot')
def forgot_password(data:EmailInput):
    if not config.EMAIL_ENABLED: raise HTTPException(503,'Email is not configured. Contact the administrator.')
    with db() as conn:
        row=conn.execute('SELECT id,email FROM users WHERE email=? AND email_verified=1 AND active=1',(data.email.lower(),)).fetchone()
        if row: issue_email_token(conn,row,'reset')
    return {'message':'If the verified account exists, a reset link has been queued.'}

@app.post('/api/password/reset')
def reset_password(data:ResetInput):
    password=hash_password(data.password)
    with db() as conn:
        uid=redeem_token(conn,data.token,'reset')
        conn.execute('UPDATE users SET password=? WHERE id=?',(password,uid))
        conn.execute('DELETE FROM sessions WHERE user_id=?',(uid,))
    return {'message':'Password changed. Sign in again.'}

@app.post('/api/login')
def login(data:Login):
    with db() as conn:
        row=conn.execute('SELECT * FROM users WHERE email=?',(data.email.lower(),)).fetchone()
        if not row or not row['active'] or not verify_password(data.password,row['password']):
            raise HTTPException(401,'Invalid credentials or disabled account.')
        if config.REQUIRE_EMAIL and not row['email_verified']: raise HTTPException(403,'Verify your email before signing in.')
        token=new_token()
        conn.execute('DELETE FROM sessions WHERE expires_at<=?',(now(),))
        conn.execute('INSERT INTO sessions VALUES(?,?,?)',(token_hash(token),row['id'],(datetime.now(timezone.utc)+timedelta(hours=8)).isoformat(timespec='seconds')))
        return {'token':token,'user':public_user(row,private=True)}

@app.post('/api/logout')
def logout(credentials:HTTPAuthorizationCredentials | None=Depends(bearer)):
    if credentials:
        with db() as conn: conn.execute('DELETE FROM sessions WHERE token_hash=?',(token_hash(credentials.credentials),))
    return {'message':'Signed out.'}

@app.get('/api/me')
def me(user=Depends(current_user)): return public_user(user,private=True)

@app.patch('/api/me')
def update_profile(data:Profile,user=Depends(current_user)):
    svc.require_role(user,'donor')
    with db() as conn:
        conn.execute('UPDATE users SET city=?,blood_group=?,available=?,last_donation=?,latitude=?,longitude=? WHERE id=?',(data.city,data.blood_group,int(data.available),str(data.last_donation) if data.last_donation else None,round(data.latitude,2) if data.latitude is not None else None,round(data.longitude,2) if data.longitude is not None else None,user['id']))
        svc.audit(conn,user['id'],'Updated donor profile')
    return {'message':'Profile updated.'}

@app.get('/api/hospitals')
def hospitals():
    with db() as conn: return [dict(r) for r in conn.execute('SELECT h.id,h.name,h.city,h.latitude,h.longitude,h.contact FROM hospitals h JOIN users u ON u.id=h.staff_id WHERE u.active=1 ORDER BY h.name')]

@app.get('/api/requests')
def list_requests(user=Depends(current_user)):
    with db() as conn:
        svc.expire_requests(conn)
        rows=conn.execute(svc.REQUEST_SELECT+' ORDER BY r.id DESC').fetchall()
        return [svc.serialize_request(conn,r,user) for r in rows if svc.can_view(r,user)]

@app.post('/api/requests',status_code=201)
def create(data:RequestCreate,user=Depends(current_user)):
    with db() as conn: return {'id':svc.create_request(conn,user,data),'message':'Request submitted for hospital review.'}

@app.post('/api/requests/{request_id}/verify')
def verify(request_id:int,data:Verification,user=Depends(current_user)):
    with db() as conn: svc.verify_request(conn,user,request_id,data)
    return {'message':'Review recorded.'}

@app.post('/api/requests/{request_id}/respond')
def respond(request_id:int,data:DonorResponse,user=Depends(current_user)):
    with db() as conn: svc.respond(conn,user,request_id,data)
    return {'message':'Response recorded. Pledges are not completed donations.'}

@app.post('/api/requests/{request_id}/receive')
def receive(request_id:int,data:Receipt,user=Depends(current_user)):
    with db() as conn: svc.record_receipt(conn,user,request_id,data.units)
    return {'message':'Received units recorded.'}

@app.post('/api/requests/{request_id}/cancel')
def cancel(request_id:int,user=Depends(current_user)):
    svc.require_role(user,'requester')
    with db() as conn:
        request=svc.get_request(conn,request_id)
        if request['requester_id']!=user['id']: raise HTTPException(403,'Not your request.')
        changed=conn.execute("UPDATE requests SET status='cancelled' WHERE id=? AND status IN ('pending','verified')",(request_id,)).rowcount
        if not changed: raise HTTPException(409,'Request is already closed.')
        svc.close_appointments(conn,request_id)
        svc.notify(conn,request['staff_id'],f'Request #{request_id} cancelled.')
        for row in conn.execute("SELECT donor_id FROM responses WHERE request_id=? AND status='pledged'",(request_id,)):
            svc.notify(conn,row['donor_id'],f'Request #{request_id} cancelled.')
        svc.audit(conn,user['id'],f'Cancelled request #{request_id}')
    return {'message':'Request cancelled.'}

@app.get('/api/me/activity')
def donor_activity(user=Depends(current_user)):
    svc.require_role(user,'donor')
    with db() as conn:
        svc.expire_requests(conn)
        return [dict(r) for r in conn.execute("""SELECT r.id, h.name AS hospital, r.blood_group, r.status AS request_status,
            p.status AS pledge_status, p.created_at FROM responses p JOIN requests r ON r.id=p.request_id
            JOIN hospitals h ON h.id=r.hospital_id WHERE p.donor_id=? ORDER BY p.created_at DESC""",(user['id'],))]

@app.get('/api/notifications')
def notifications(user=Depends(current_user)):
    with db() as conn: return [dict(r) for r in conn.execute('SELECT id,message,created_at,is_read FROM notifications WHERE user_id=? ORDER BY id DESC LIMIT 100',(user['id'],))]

@app.get('/api/notifications/pulse')
def notification_pulse(user=Depends(current_user)):
    with db() as conn:
        return notification_counts(conn, user['id'])

@app.post('/api/notifications/read')
def read_notifications(user=Depends(current_user)):
    with db() as conn: conn.execute('UPDATE notifications SET is_read=1 WHERE user_id=?',(user['id'],))
    return {'message':'Notifications marked as read.'}

@app.get('/api/admin/users')
def users(user=Depends(current_user)):
    svc.require_role(user,'admin')
    with db() as conn: return [public_user(r) for r in conn.execute('SELECT * FROM users ORDER BY id')]

@app.patch('/api/admin/users/{user_id}')
def moderate(user_id:int,data:Active,user=Depends(current_user)):
    svc.require_role(user,'admin')
    if user_id==user['id']: raise HTTPException(409,'Cannot disable your own account.')
    with db() as conn:
        row=conn.execute('SELECT role FROM users WHERE id=?',(user_id,)).fetchone()
        if not row: raise HTTPException(404,'User not found.')
        if row['role'] in ('admin','hospital'): raise HTTPException(403,'Staff accounts require offline administration.')
        conn.execute('UPDATE users SET active=? WHERE id=?',(int(data.active),user_id))
        if not data.active: conn.execute('DELETE FROM sessions WHERE user_id=?',(user_id,))
        svc.audit(conn,user['id'],f'Set account #{user_id} active={data.active}')
    return {'message':'Account updated.'}

@app.get('/api/admin/audit')
def audit_log(user=Depends(current_user)):
    svc.require_role(user,'admin')
    with db() as conn: return [dict(r) for r in conn.execute('SELECT a.id,u.name,a.action,a.created_at FROM audit a JOIN users u ON u.id=a.user_id ORDER BY a.id DESC LIMIT 100')]

@app.get('/api/resources')
async def resources():
    return await fetch_resources()

@app.post('/api/admin/hospitals',status_code=201)
def add_hospital(data:HospitalCreate,user=Depends(current_user)):
    svc.require_role(user,'admin')
    password=hash_password(data.password)
    with db() as conn:
        if conn.execute('SELECT id FROM users WHERE email=?',(data.email,)).fetchone(): raise HTTPException(409,'Staff email already exists.')
        if conn.execute('SELECT id FROM hospitals WHERE lower(name)=lower(?) AND lower(city)=lower(?)',(data.name,data.city)).fetchone(): raise HTTPException(409,'Hospital already exists.')
        conn.execute("INSERT INTO users(name,email,password,role,city) VALUES(?,?,?,'hospital',?)",(data.staff_name,data.email,password,data.city))
        staff=conn.execute('SELECT id,email FROM users WHERE email=?',(data.email,)).fetchone()
        conn.execute('INSERT INTO hospitals(name,city,staff_id,latitude,longitude,contact) VALUES(?,?,?,?,?,?)',(data.name,data.city,staff['id'],data.latitude,data.longitude,data.contact))
        hospital_id=conn.execute('SELECT id FROM hospitals WHERE staff_id=?',(staff['id'],)).fetchone()[0]
        conn.execute('INSERT INTO hospital_authorizations(hospital_id,confirmed_by,reference,created_at) VALUES(?,?,?,?)',(hospital_id,user['id'],data.authorization_reference,now()))
        if config.EMAIL_ENABLED: issue_email_token(conn,staff,'verify')
        svc.audit(conn,user['id'],f'Onboarded hospital: {data.name}')
    return {'message':'Hospital added. Share initial credentials with authorized staff securely.'}


from .extra_api import version3_router
app.include_router(version3_router(current_user))
app.add_api_websocket_route('/ws/notifications',notifications_socket)
