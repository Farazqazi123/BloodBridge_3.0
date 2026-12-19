"""Hospital-reported stock, appointments, confirmed donation and messaging rules."""
from datetime import date, datetime, timezone
from fastapi import HTTPException
from .database import now
from .services import require_role, get_request, can_view, notify, audit, record_receipt

APPOINTMENT_SELECT = """SELECT a.*,r.hospital_id,r.blood_group,r.status AS request_status,
 h.name AS hospital,h.staff_id,u.name AS donor_name
 FROM appointments a JOIN requests r ON r.id=a.request_id
 JOIN hospitals h ON h.id=r.hospital_id JOIN users u ON u.id=a.donor_id"""

def staff_hospital(conn,user):
    require_role(user,'hospital')
    row=conn.execute('SELECT id FROM hospitals WHERE staff_id=?',(user['id'],)).fetchone()
    if not row: raise HTTPException(403,'No hospital assigned.')
    return row['id']

def stock_summary(conn):
    return [dict(r) for r in conn.execute("""SELECT s.hospital_id,h.name AS hospital,h.city,s.blood_group,
      SUM(s.units) AS units,MAX(s.updated_at) AS last_updated
      FROM stock_batches s JOIN hospitals h ON h.id=s.hospital_id JOIN users u ON u.id=h.staff_id
      WHERE s.expires_on>? AND s.units>0 AND u.active=1
      GROUP BY s.hospital_id,h.name,h.city,s.blood_group ORDER BY h.name,s.blood_group""",(date.today().isoformat(),))]

def add_stock(conn,user,data):
    hospital=staff_hospital(conn,user)
    if conn.execute('SELECT id FROM stock_batches WHERE hospital_id=? AND batch_ref=?',(hospital,data.batch_ref)).fetchone():
        raise HTTPException(409,'Batch reference already exists.')
    conn.execute('INSERT INTO stock_batches(hospital_id,blood_group,batch_ref,units,expires_on,updated_at) VALUES(?,?,?,?,?,?)',
                 (hospital,data.blood_group,data.batch_ref,data.units,data.expires_on.isoformat(),now()))
    audit(conn,user['id'],'Added stock batch '+data.batch_ref)

def update_stock(conn,user,batch_id,units):
    hospital=staff_hospital(conn,user)
    changed=conn.execute('UPDATE stock_batches SET units=?,updated_at=? WHERE id=? AND hospital_id=?',
                         (units,now(),batch_id,hospital)).rowcount
    if not changed: raise HTTPException(404,'Stock batch not found for your hospital.')
    audit(conn,user['id'],f'Updated stock batch #{batch_id}')

def get_appointment(conn,user,appointment_id):
    row=conn.execute(APPOINTMENT_SELECT+' WHERE a.id=?',(appointment_id,)).fetchone()
    if not row: raise HTTPException(404,'Appointment not found.')
    if not ((user['role']=='donor' and row['donor_id']==user['id']) or
            (user['role']=='hospital' and row['staff_id']==user['id'])):
        raise HTTPException(403,'Appointment belongs to another user.')
    return row

def list_appointments(conn,user):
    require_role(user,'donor','hospital')
    where='a.donor_id=?' if user['role']=='donor' else 'h.staff_id=?'
    return [dict(r) for r in conn.execute(APPOINTMENT_SELECT+' WHERE '+where+' ORDER BY a.scheduled_at DESC',(user['id'],))]

def book_appointment(conn,user,data):
    require_role(user,'donor')
    request=get_request(conn,data.request_id)
    pledge=conn.execute("SELECT status FROM responses WHERE request_id=? AND donor_id=?",(data.request_id,user['id'])).fetchone()
    if request['status']!='verified' or not pledge or pledge['status']!='pledged' or not can_view(request,user) or not user['available']:
        raise HTTPException(409,'An active matching pledge is required.')
    when=data.scheduled_at.astimezone(timezone.utc)
    if when<=datetime.now(timezone.utc) or when>=datetime.fromisoformat(request['expires_at']):
        raise HTTPException(422,'Choose a future appointment before the request expires.')
    old=conn.execute('SELECT status FROM appointments WHERE request_id=? AND donor_id=?',(data.request_id,user['id'])).fetchone()
    if old and old['status'] not in ('cancelled','rejected','expired'):
        raise HTTPException(409,'You already have an active or completed appointment.')
    if conn.execute("SELECT id FROM appointments WHERE donor_id=? AND scheduled_at=? AND status IN ('pending','approved')",
                    (user['id'],when.isoformat(timespec='seconds'))).fetchone():
        raise HTTPException(409,'You already have an appointment at this time.')
    conn.execute("""INSERT INTO appointments(request_id,donor_id,scheduled_at,status,created_at,updated_at)
       VALUES(?,?,?,'pending',?,?) ON CONFLICT(request_id,donor_id) DO UPDATE SET
       scheduled_at=excluded.scheduled_at,status='pending',updated_at=excluded.updated_at""",
                 (data.request_id,user['id'],when.isoformat(timespec='seconds'),now(),now()))
    notify(conn,request['staff_id'],f'Donor requested an appointment for request #{data.request_id}.')

def review_appointment(conn,user,appointment_id,decision):
    a=get_appointment(conn,user,appointment_id)
    if decision=='cancel':
        if a['status'] not in ('pending','approved'): raise HTTPException(409,'Appointment is closed.')
        status='cancelled'
    else:
        require_role(user,'hospital')
        if a['status']!='pending' or a['request_status']!='verified' or a['scheduled_at']<=now():
            raise HTTPException(409,'Only future pending appointments on open requests can be reviewed.')
        status='approved' if decision=='approve' else 'rejected'
        if status=='approved' and conn.execute("SELECT id FROM appointments WHERE donor_id=? AND scheduled_at=? AND status='approved' AND id<>?",(a['donor_id'],a['scheduled_at'],appointment_id)).fetchone():
            raise HTTPException(409,'Donor already has an approved appointment at this time.')
    conn.execute('UPDATE appointments SET status=?,updated_at=? WHERE id=?',(status,now(),appointment_id))
    notify(conn,a['staff_id'] if user['role']=='donor' else a['donor_id'],f'Appointment #{appointment_id} {status}.')

def complete_appointment(conn,user,appointment_id,data):
    require_role(user,'hospital')
    a=get_appointment(conn,user,appointment_id)
    if a['status']!='approved' or a['request_status']!='verified':
        raise HTTPException(409,'An approved appointment on an open request is required.')
    if datetime.fromisoformat(a['scheduled_at'])>datetime.now(timezone.utc):
        raise HTTPException(409,'The appointment time has not arrived.')
    # Record only a staff-confirmed actual collection, never a pledge or clinical advice.
    record_receipt(conn,user,a['request_id'],data.units,closing_appointment_id=appointment_id)
    conn.execute('UPDATE appointments SET status=?,updated_at=? WHERE id=?',('completed',now(),appointment_id))
    conn.execute('''INSERT INTO donations(appointment_id,donor_id,hospital_id,request_id,blood_group,units,confirmed_by,confirmed_at)
        VALUES(?,?,?,?,?,?,?,?)''',(appointment_id,a['donor_id'],a['hospital_id'],a['request_id'],a['blood_group'],data.units,user['id'],now()))
    conn.execute('UPDATE users SET last_donation=? WHERE id=?',(date.today().isoformat(),a['donor_id']))
    notify(conn,a['donor_id'],f'Hospital confirmed collection for appointment #{appointment_id}.')
    audit(conn,user['id'],f'Confirmed completed donation for appointment #{appointment_id}')

def appointment_messages(conn,user,appointment_id):
    get_appointment(conn,user,appointment_id)
    return [dict(r) for r in conn.execute('''SELECT m.id,m.sender_id,u.name AS sender,m.body,m.created_at
      FROM appointment_messages m JOIN users u ON u.id=m.sender_id
      WHERE m.appointment_id=? ORDER BY m.id DESC LIMIT 100''',(appointment_id,))][::-1]

def send_appointment_message(conn,user,appointment_id,body):
    a=get_appointment(conn,user,appointment_id)
    if a['status'] not in ('pending','approved'): raise HTTPException(409,'Messaging is closed for this appointment.')
    conn.execute('INSERT INTO appointment_messages(appointment_id,sender_id,body,created_at) VALUES(?,?,?,?)',
                 (appointment_id,user['id'],body,now()))
    notify(conn,a['staff_id'] if user['role']=='donor' else a['donor_id'],f'New message in appointment #{appointment_id}.')
