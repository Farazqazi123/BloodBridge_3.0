"""Version 3 API routes. Existing authentication and database services are reused."""
from fastapi import APIRouter, Depends, HTTPException
from . import config, operations as op, services as svc
from .database import db,now
from .models import (StockCreate,StockUpdate,AppointmentCreate,AppointmentReview,ConfirmDonation,
                     MessageCreate,RouteInput,Coordinates,ReportCreate,PasswordChange,DeactivateAccount)
from .maps import road_estimate
from .limits import limiter
from .security import verify_password,hash_password

def version3_router(current_user):
    router=APIRouter(prefix='/api')
    auth=Depends(current_user)

    @router.get('/map-config')
    def map_config():
        return {'browser_key':config.GOOGLE_MAPS_BROWSER_KEY,'map_id':config.GOOGLE_MAP_ID,'routes_enabled':bool(config.GOOGLE_ROUTES_SERVER_KEY)}

    @router.post('/route')
    async def route(data:RouteInput,user=auth):
        if not limiter.allow(('route',user['id']),10,60): raise HTTPException(429,'Route request limit reached.')
        with db() as conn:
            h=conn.execute('SELECT latitude,longitude FROM hospitals WHERE id=?',(data.hospital_id,)).fetchone()
            if not h: raise HTTPException(404,'Hospital not found.')
            destination=(h['latitude'],h['longitude'])
        return await road_estimate((data.latitude,data.longitude),destination)

    @router.patch('/me/location')
    def location(data:Coordinates,user=auth):
        svc.require_role(user,'donor')
        with db() as conn:
            conn.execute('UPDATE users SET latitude=?,longitude=? WHERE id=?',
                         (round(data.latitude,2) if data.latitude is not None else None,
                          round(data.longitude,2) if data.longitude is not None else None,user['id']))
        return {'message':'Approximate location saved.' if data.latitude is not None else 'Stored location cleared.'}

    @router.get('/inventory')
    def inventory(user=auth):
        with db() as conn: return op.stock_summary(conn)

    @router.get('/inventory/batches')
    def stock_batches(user=auth):
        with db() as conn:
            hospital=op.staff_hospital(conn,user)
            return [dict(r) for r in conn.execute('SELECT * FROM stock_batches WHERE hospital_id=? ORDER BY expires_on',(hospital,))]

    @router.post('/inventory/batches',status_code=201)
    def add_batch(data:StockCreate,user=auth):
        with db() as conn: op.add_stock(conn,user,data)
        return {'message':'Stock batch added. Hospital-reported stock is not a reservation.'}

    @router.patch('/inventory/batches/{batch_id}')
    def update_batch(batch_id:int,data:StockUpdate,user=auth):
        with db() as conn: op.update_stock(conn,user,batch_id,data.units)
        return {'message':'Stock updated.'}

    @router.get('/appointments')
    def appointments(user=auth):
        with db() as conn:
            svc.expire_requests(conn)
            return op.list_appointments(conn,user)

    @router.post('/appointments',status_code=201)
    def book(data:AppointmentCreate,user=auth):
        with db() as conn: op.book_appointment(conn,user,data)
        return {'message':'Appointment requested. Wait for hospital approval.'}

    @router.post('/appointments/{appointment_id}/review')
    def review(appointment_id:int,data:AppointmentReview,user=auth):
        with db() as conn:
            svc.expire_requests(conn)
            op.review_appointment(conn,user,appointment_id,data.decision)
        return {'message':'Appointment updated.'}

    @router.post('/appointments/{appointment_id}/complete')
    def complete(appointment_id:int,data:ConfirmDonation,user=auth):
        with db() as conn:
            svc.expire_requests(conn)
            op.complete_appointment(conn,user,appointment_id,data)
        return {'message':'Actual hospital-confirmed collection recorded.'}

    @router.get('/donations')
    def donations(user=auth):
        svc.require_role(user,'donor','hospital','admin')
        with db() as conn:
            query='''SELECT d.id,d.appointment_id,d.request_id,d.blood_group,d.units,d.confirmed_at,
                 h.name AS hospital,u.name AS donor_name FROM donations d
                 JOIN hospitals h ON h.id=d.hospital_id JOIN users u ON u.id=d.donor_id'''
            if user['role']=='donor': query+=' WHERE d.donor_id=?';params=(user['id'],)
            elif user['role']=='hospital': query+=' WHERE h.staff_id=?';params=(user['id'],)
            else: params=()
            return [dict(r) for r in conn.execute(query+' ORDER BY d.confirmed_at DESC',params)]

    @router.get('/appointments/{appointment_id}/messages')
    def messages(appointment_id:int,user=auth):
        with db() as conn: return op.appointment_messages(conn,user,appointment_id)

    @router.post('/appointments/{appointment_id}/messages',status_code=201)
    def message(appointment_id:int,data:MessageCreate,user=auth):
        if not limiter.allow(('message',user['id']),30,60): raise HTTPException(429,'Messaging limit reached.')
        with db() as conn: op.send_appointment_message(conn,user,appointment_id,data.body)
        return {'message':'Message sent.'}

    @router.get('/admin/analytics')
    def analytics(user=auth):
        svc.require_role(user,'admin')
        with db() as conn:
            svc.expire_requests(conn)
            counts={k:conn.execute(q).fetchone()[0] for k,q in {
                'donors':"SELECT COUNT(*) FROM users WHERE role='donor' AND active=1",
                'available':"SELECT COUNT(*) FROM users WHERE role='donor' AND active=1 AND available=1",
                'hospitals':'SELECT COUNT(*) FROM hospitals',
                'requests':'SELECT COUNT(*) FROM requests',
                'fulfilled':"SELECT COUNT(*) FROM requests WHERE status='fulfilled'",
                'donations':'SELECT COUNT(*) FROM donations',
                'open_reports':"SELECT COUNT(*) FROM reports WHERE status='open'"
            }.items()}
            counts['by_group']=[dict(r) for r in conn.execute('SELECT blood_group,COUNT(*) AS total FROM requests GROUP BY blood_group ORDER BY total DESC')]
            counts['by_status']=[dict(r) for r in conn.execute('SELECT status,COUNT(*) AS total FROM requests GROUP BY status')]
            return counts

    @router.post('/reports',status_code=201)
    def create_report(data:ReportCreate,user=auth):
        with db() as conn:
            request=svc.get_request(conn,data.request_id)
            if not svc.can_view(request,user): raise HTTPException(403,'Request is not visible to you.')
            if conn.execute('SELECT id FROM reports WHERE reporter_id=? AND request_id=?',(user['id'],data.request_id)).fetchone(): raise HTTPException(409,'Already reported.')
            conn.execute('INSERT INTO reports(reporter_id,request_id,reason,created_at) VALUES(?,?,?,?)',(user['id'],data.request_id,data.reason,now()))
            for admin in conn.execute("SELECT id FROM users WHERE role='admin' AND active=1"):
                svc.notify(conn,admin['id'],f'Request #{data.request_id} was reported for review.')
        return {'message':'Report submitted to administration.'}

    @router.get('/admin/reports')
    def reports(user=auth):
        svc.require_role(user,'admin')
        with db() as conn:
            return [dict(r) for r in conn.execute('SELECT id,request_id,reason,status,created_at FROM reports ORDER BY id DESC')]

    @router.post('/admin/reports/{report_id}/resolve')
    def resolve_report(report_id:int,user=auth):
        svc.require_role(user,'admin')
        with db() as conn:
            if not conn.execute("UPDATE reports SET status='resolved' WHERE id=? AND status='open'",(report_id,)).rowcount:
                raise HTTPException(404,'No open report with that ID.')
            svc.audit(conn,user['id'],f'Resolved report #{report_id}')
        return {'message':'Report marked reviewed.'}

    @router.post('/password/change')
    def change_password(data:PasswordChange,user=auth):
        if not limiter.allow(('password',user['id']),5,300): raise HTTPException(429,'Try again later.')
        with db() as conn:
            row=conn.execute('SELECT password FROM users WHERE id=?',(user['id'],)).fetchone()
            if not verify_password(data.current_password,row['password']): raise HTTPException(400,'Current password is incorrect.')
            conn.execute('UPDATE users SET password=? WHERE id=?',(hash_password(data.new_password),user['id']))
            conn.execute('DELETE FROM sessions WHERE user_id=?',(user['id'],))
            svc.audit(conn,user['id'],'Changed password; all sessions revoked')
        return {'message':'Password changed. Sign in again.'}

    @router.post('/me/deactivate')
    def deactivate(data:DeactivateAccount,user=auth):
        svc.require_role(user,'donor','requester')
        if not limiter.allow(('deactivate',user['id']),5,300): raise HTTPException(429,'Try again later.')
        with db() as conn:
            svc.expire_requests(conn)
            row=conn.execute('SELECT password FROM users WHERE id=?',(user['id'],)).fetchone()
            if not verify_password(data.password,row['password']): raise HTTPException(400,'Password is incorrect.')
            if conn.execute("SELECT id FROM requests WHERE requester_id=? AND status IN ('pending','verified')",(user['id'],)).fetchone() or conn.execute("SELECT p.request_id FROM responses p JOIN requests r ON r.id=p.request_id WHERE p.donor_id=? AND p.status='pledged' AND r.status='verified'",(user['id'],)).fetchone():
                raise HTTPException(409,'Close your open requests or withdraw active pledges first.')
            conn.execute('UPDATE users SET active=0,available=0,latitude=NULL,longitude=NULL WHERE id=?',(user['id'],))
            conn.execute('DELETE FROM sessions WHERE user_id=?',(user['id'],))
            svc.audit(conn,user['id'],'Self-deactivated account and cleared matching location')
        return {'message':'Account deactivated. Contact administration for recovery.'}

    return router
