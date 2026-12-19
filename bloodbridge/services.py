"""Business rules independent of HTTP transport."""
from datetime import datetime, timedelta, timezone
from fastapi import HTTPException
from .database import now
from .location import in_matching_area, distance_to_hospital
from .mail import queue_notice

REQUEST_SELECT = '''SELECT r.*, h.name AS hospital, h.city, h.staff_id, h.latitude AS hospital_latitude, h.longitude AS hospital_longitude, h.contact
FROM requests r JOIN hospitals h ON h.id=r.hospital_id'''


def require_role(user, *roles):
    if user['role'] not in roles:
        raise HTTPException(403, 'You do not have permission for this action.')


def notify(conn, user_id, message):
    conn.execute('INSERT INTO notifications(user_id,message,created_at) VALUES(?,?,?)',(user_id,message,now()))
    queue_notice(conn, user_id, message)


def audit(conn, user_id, action):
    conn.execute('INSERT INTO audit(user_id,action,created_at) VALUES(?,?,?)',(user_id,action,now()))


def expire_requests(conn):
    expired=conn.execute("SELECT id,requester_id FROM requests WHERE status IN ('pending','verified') AND expires_at<=?",(now(),)).fetchall()
    for row in expired:
        conn.execute("UPDATE requests SET status='expired' WHERE id=?",(row['id'],))
        close_appointments(conn,row['id'],'expired')
        notify(conn,row['requester_id'],f'Request #{row["id"]} expired.')
    conn.execute("UPDATE appointments SET status='expired',updated_at=? WHERE status='pending' AND scheduled_at<=?",(now(),now()))

def close_appointments(conn,request_id,status='cancelled',exclude_id=0):
    rows=conn.execute("SELECT id,donor_id FROM appointments WHERE request_id=? AND status IN ('pending','approved') AND id<>?",(request_id,exclude_id)).fetchall()
    for row in rows:
        conn.execute('UPDATE appointments SET status=?,updated_at=? WHERE id=?',(status,now(),row['id']))
        notify(conn,row['donor_id'],f'Appointment #{row["id"]} {status} because its request closed.')


def get_request(conn, request_id):
    expire_requests(conn)
    row = conn.execute(REQUEST_SELECT+' WHERE r.id=?',(request_id,)).fetchone()
    if not row:
        raise HTTPException(404,'Request not found.')
    return row


def matching_donors(conn, request):
    rows = conn.execute("""SELECT * FROM users WHERE role='donor' AND active=1 AND available=1
        AND blood_group=? ORDER BY id""", (request['blood_group'],)).fetchall()
    from .config import REQUIRE_EMAIL
    matches=[row for row in rows if in_matching_area(row, request) and (not REQUIRE_EMAIL or row['email_verified'])]
    return sorted(matches,key=lambda row: (distance_to_hospital(row,request) is None,distance_to_hospital(row,request) or 0))


def can_view(request, user):
    if user['role']=='admin': return True
    if user['role']=='requester': return request['requester_id']==user['id']
    if user['role']=='hospital': return request['staff_id']==user['id']
    return (request['status']=='verified' and request['blood_group']==user['blood_group']
            and in_matching_area(user, request))


def serialize_request(conn, request, user):
    keys = ('id','hospital','city','blood_group','units','received','urgency','status','created_at','expires_at')
    result = {key:request[key] for key in keys}
    result['pledges'] = conn.execute("SELECT count(*) FROM responses WHERE request_id=? AND status='pledged'",(request['id'],)).fetchone()[0]
    if user['role']!='donor':
        result['verification_note']=request['verification_note']
        result['hospital_reference']=request['hospital_reference']
        result['match_count']=len(matching_donors(conn,request)) if request['status']=='verified' else 0
    else:
        row=conn.execute('SELECT status FROM responses WHERE request_id=? AND donor_id=?',(request['id'],user['id'])).fetchone()
        result['my_response']=row['status'] if row else None
        distance = distance_to_hospital(user, request)
        result['distance_km'] = round(distance, 1) if distance is not None else None
        result['hospital_latitude']=request['hospital_latitude']
        result['hospital_longitude']=request['hospital_longitude']
        result['contact']=request['contact'] if row and row['status']=='pledged' else None
    return result


def create_request(conn,user,data):
    require_role(user,'requester')
    hospital=conn.execute('SELECT id,staff_id FROM hospitals WHERE id=?',(data.hospital_id,)).fetchone()
    if not hospital: raise HTTPException(404,'Hospital not found.')
    duplicate = conn.execute("SELECT id FROM requests WHERE requester_id=? AND hospital_id=? AND blood_group=? AND status IN ('pending','verified') AND expires_at>?", (user['id'],data.hospital_id,data.blood_group,now())).fetchone()
    if duplicate: raise HTTPException(409,'An active request for this hospital and blood group already exists.')
    expires=(datetime.now(timezone.utc)+timedelta(hours=48)).isoformat(timespec='seconds')
    cursor=conn.execute('INSERT INTO requests(requester_id,hospital_id,blood_group,units,urgency,created_at,expires_at,hospital_reference) VALUES(?,?,?,?,?,?,?,?)',
        (user['id'],data.hospital_id,data.blood_group,data.units,data.urgency,now(),expires,data.hospital_reference))
    request_id=cursor.lastrowid
    notify(conn,hospital['staff_id'],f'Request #{request_id} awaits verification.')
    audit(conn,user['id'],f'Created request #{request_id}')
    return request_id


def verify_request(conn,user,request_id,data):
    require_role(user,'hospital')
    request=get_request(conn,request_id)
    if request['staff_id']!=user['id']: raise HTTPException(403,'Not your hospital request.')
    status='verified' if data.decision=='approve' else 'rejected'
    changed=conn.execute("UPDATE requests SET status=?,verification_note=?,urgency=? WHERE id=? AND status='pending'",(status,data.note,data.urgency,request_id)).rowcount
    if not changed: raise HTTPException(409,'Only pending requests can be reviewed.')
    notify(conn,request['requester_id'],f'Request #{request_id} was {status}.')
    if status=='verified':
        for donor in matching_donors(conn,request):
            notify(conn,donor['id'],f'A verified {request["blood_group"]} request #{request_id} is available in {request["city"]}.')
    audit(conn,user['id'],f'{status.title()} request #{request_id}')


def respond(conn,user,request_id,data):
    require_role(user,'donor')
    request=get_request(conn,request_id)
    existing=conn.execute('SELECT status FROM responses WHERE request_id=? AND donor_id=?',(request_id,user['id'])).fetchone()
    if data.decision=='withdrawn':
        if not existing or existing['status']!='pledged' or request['status']!='verified':
            raise HTTPException(409,'No active pledge to withdraw.')
    elif not can_view(request,user) or not user['available']:
        raise HTTPException(409,'Request is not open to this available donor.')
    if existing and existing['status']==data.decision: return
    conn.execute('''INSERT INTO responses(request_id,donor_id,status,created_at) VALUES(?,?,?,?)
        ON CONFLICT(request_id,donor_id) DO UPDATE SET status=excluded.status,created_at=excluded.created_at''',
        (request_id,user['id'],data.decision,now()))
    if data.decision=='withdrawn':
        conn.execute("UPDATE appointments SET status='cancelled',updated_at=? WHERE request_id=? AND donor_id=? AND status IN ('pending','approved')",(now(),request_id,user['id']))
    notify(conn,request['requester_id'],f'A donor {data.decision} for request #{request_id}.')
    notify(conn,request['staff_id'],f'A donor {data.decision} for request #{request_id}.')
    audit(conn,user['id'],f'{data.decision.title()} request #{request_id}')


def record_receipt(conn,user,request_id,units,closing_appointment_id=0):
    require_role(user,'hospital')
    request=get_request(conn,request_id)
    if request['staff_id']!=user['id']: raise HTTPException(403,'Not your hospital request.')
    if request['status']!='verified' or request['received']+units>request['units']:
        raise HTTPException(409,'Request closed or received units exceed requested units.')
    changed=conn.execute("UPDATE requests SET received=received+?,status=CASE WHEN received+?=units THEN 'fulfilled' ELSE 'verified' END WHERE id=? AND status='verified' AND received+?<=units",(units,units,request_id,units)).rowcount
    if not changed: raise HTTPException(409,'Request changed; refresh and try again.')
    notify(conn,request['requester_id'],f'Hospital recorded {units} received unit(s) for request #{request_id}.')
    if request['received']+units==request['units']:
        close_appointments(conn,request_id,exclude_id=closing_appointment_id)
        for donor in conn.execute("SELECT donor_id FROM responses WHERE request_id=? AND status='pledged'",(request_id,)):
            notify(conn,donor['donor_id'],f'Request #{request_id} has been fulfilled. No further pledges are needed.')
    audit(conn,user['id'],f'Recorded {units} unit(s) for request #{request_id}')
