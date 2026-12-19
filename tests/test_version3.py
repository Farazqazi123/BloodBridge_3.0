"""Integrated v3 regression tests; isolated databases and synthetic identities."""
from datetime import datetime, timedelta, timezone, date
import pytest
from bloodbridge import config,database
from bloodbridge.limits import RateLimiter,limiter
from bloodbridge.realtime import expire_once
from test_bloodbridge import client, login, register, add_admin, add_hospital, profile, request, approve, PASSWORD

@pytest.fixture(autouse=True)
def reset_limits():
    with limiter.lock: limiter.entries.clear()

@pytest.fixture
def scenario(client):
    admin=add_admin(client);staff=add_hospital(client,admin)
    requester=register(client,'request@example.test','requester')
    donor=register(client,'volunteer@example.test')
    assert profile(client,donor).status_code==200
    rid=request(client,requester)
    assert approve(client,staff,rid).status_code==200
    assert client.post(f'/api/requests/{rid}/respond',headers=donor,json={'decision':'pledged'}).status_code==200
    return admin,staff,requester,donor,rid

def book(client,donor,rid):
    at=(datetime.now(timezone.utc)+timedelta(minutes=10)).isoformat()
    response=client.post('/api/appointments',headers=donor,json={'request_id':rid,'scheduled_at':at})
    assert response.status_code==201,response.text
    return client.get('/api/appointments',headers=donor).json()[0]['id']

def test_appointment_message_and_confirmed_collection(client,scenario):
    admin,staff,requester,donor,rid=scenario
    aid=book(client,donor,rid)
    assert client.post('/api/appointments',headers=donor,json={'request_id':rid,'scheduled_at':(datetime.now(timezone.utc)+timedelta(minutes=15)).isoformat()}).status_code==409
    assert client.post(f'/api/appointments/{aid}/review',headers=donor,json={'decision':'approve'}).status_code==403
    assert client.get(f'/api/appointments/{aid}/messages',headers=requester).status_code==403
    assert client.post(f'/api/appointments/{aid}/messages',headers=donor,json={'body':'Please confirm the time.'}).status_code==201
    assert client.get(f'/api/appointments/{aid}/messages',headers=staff).json()[0]['body']=='Please confirm the time.'
    assert client.post(f'/api/appointments/{aid}/review',headers=staff,json={'decision':'approve'}).status_code==200
    payload={'units':1,'screened_and_collected':True}
    assert client.post(f'/api/appointments/{aid}/complete',headers=staff,json=payload).status_code==409
    # Advance the synthetic appointment into the past to simulate actual attendance.
    with database.db() as conn:
        conn.execute('UPDATE appointments SET scheduled_at=? WHERE id=?',((datetime.now(timezone.utc)-timedelta(minutes=1)).isoformat(),aid))
    assert client.get('/api/donations',headers=donor).json()==[]
    assert client.post(f'/api/appointments/{aid}/complete',headers=staff,json={**payload,'screened_and_collected':False}).status_code==422
    assert client.post(f'/api/appointments/{aid}/complete',headers=donor,json=payload).status_code==403
    assert client.post(f'/api/appointments/{aid}/complete',headers=staff,json=payload).status_code==200
    assert client.post(f'/api/appointments/{aid}/complete',headers=staff,json=payload).status_code==409
    records=client.get('/api/donations',headers=donor).json()
    assert len(records)==1 and records[0]['units']==1
    assert client.get('/api/requests',headers=requester).json()[0]['received']==1
    assert client.get('/api/admin/analytics',headers=admin).json()['donations']==1
    assert client.get('/api/me',headers=donor).json()['last_donation']==date.today().isoformat()

def test_stock_scope_expiry_and_update(client,scenario):
    admin,staff,requester,donor,rid=scenario
    stock={'blood_group':'O+','batch_ref':'TEST-1','units':4,'expires_on':(date.today()+timedelta(days=3)).isoformat()}
    assert client.post('/api/inventory/batches',headers=donor,json=stock).status_code==403
    assert client.post('/api/inventory/batches',headers=staff,json=stock).status_code==201
    assert client.post('/api/inventory/batches',headers=staff,json=stock).status_code==409
    assert client.post('/api/inventory/batches',headers=staff,json={**stock,'batch_ref':'BAD','expires_on':date.today().isoformat()}).status_code==422
    bid=client.get('/api/inventory/batches',headers=staff).json()[0]['id']
    assert client.get('/api/inventory',headers=requester).json()[0]['units']==4
    assert client.patch(f'/api/inventory/batches/{bid}',headers=staff,json={'units':-1}).status_code==422
    assert client.patch(f'/api/inventory/batches/{bid}',headers=staff,json={'units':2}).status_code==200
    assert client.get('/api/inventory',headers=requester).json()[0]['units']==2
    with database.db() as conn: conn.execute('UPDATE stock_batches SET expires_on=?',(date.today().isoformat(),))
    assert client.get('/api/inventory',headers=requester).json()==[]

def test_cancel_appointment_on_withdrawal_and_expiry(client,scenario):
    admin,staff,requester,donor,rid=scenario
    aid=book(client,donor,rid)
    assert client.post(f'/api/requests/{rid}/respond',headers=donor,json={'decision':'withdrawn'}).status_code==200
    assert client.get('/api/appointments',headers=donor).json()[0]['status']=='cancelled'
    assert client.post(f'/api/requests/{rid}/respond',headers=donor,json={'decision':'pledged'}).status_code==200
    book(client,donor,rid)
    with database.db() as conn:
        conn.execute('UPDATE requests SET expires_at=? WHERE id=?',((datetime.now(timezone.utc)-timedelta(seconds=1)).isoformat(),rid))
    expire_once()
    assert client.get('/api/appointments',headers=donor).json()[0]['status']=='expired'

def test_reports_password_and_location(client,scenario):
    admin,staff,requester,donor,rid=scenario
    assert client.post('/api/reports',headers=donor,json={'request_id':rid,'reason':'Test report for review'}).status_code==201
    assert client.get('/api/admin/reports',headers=donor).status_code==403
    report=client.get('/api/admin/reports',headers=admin).json()[0]
    assert client.post('/api/admin/reports/'+str(report['id'])+'/resolve',headers=admin).status_code==200
    assert client.patch('/api/me/location',headers=requester,json={'latitude':34,'longitude':71}).status_code==403
    assert client.patch('/api/me/location',headers=donor,json={'latitude':34.0193,'longitude':71.5592}).status_code==200
    assert client.get('/api/me',headers=donor).json()['latitude']==34.02
    assert client.patch('/api/me/location',headers=donor,json={'latitude':None,'longitude':None}).status_code==200
    assert client.get('/api/me',headers=donor).json()['latitude'] is None
    assert client.post('/api/password/change',headers=donor,json={'current_password':'wrong','new_password':'NewPassword12345'}).status_code==400
    assert client.post('/api/password/change',headers=donor,json={'current_password':PASSWORD,'new_password':'NewPassword12345'}).status_code==200
    assert client.get('/api/me',headers=donor).status_code==401

def test_websocket_authenticated_updates(client,scenario):
    admin,staff,requester,donor,rid=scenario
    with client.websocket_connect('/ws/notifications') as ws:
        ws.send_json({'token':donor['Authorization'].split(' ')[1]})
        first=ws.receive_json()
        assert first['type']=='notifications' and first['unread']>=1
        with database.db() as conn:
            uid=conn.execute("SELECT id FROM users WHERE email='volunteer@example.test'").fetchone()[0]
            conn.execute('INSERT INTO notifications(user_id,message,created_at) VALUES(?,?,?)',(uid,'New test alert',database.now()))
        update=ws.receive_json()
        assert update['latest']>first['latest'] and update['unread']==first['unread']+1

def test_optional_maps_fallback_and_limiter(client,scenario,monkeypatch):
    admin,staff,requester,donor,rid=scenario
    monkeypatch.setattr(config,'GOOGLE_ROUTES_SERVER_KEY','')
    assert client.post('/api/route',headers=donor,json={'hospital_id':1,'latitude':34,'longitude':71}).status_code==503
    assert not client.get('/api/map-config').json()['routes_enabled']
    limit=RateLimiter()
    assert limit.allow('test',2,60) and limit.allow('test',2,60) and not limit.allow('test',2,60)
    assert client.get('/static/features.js').status_code==200

def test_google_route_adapter_mock(client,scenario,monkeypatch):
    from bloodbridge import maps
    import httpx
    admin,staff,requester,donor,rid=scenario
    monkeypatch.setattr(config,'GOOGLE_ROUTES_SERVER_KEY','test-server-key')
    original=httpx.AsyncClient
    def handler(req):
        import json
        assert req.url.host=='routes.googleapis.com'
        assert req.headers['X-Goog-Api-Key']=='test-server-key'
        data=json.loads(req.content)
        assert data['travelMode']=='DRIVE'
        assert data['destination']['location']['latLng']['latitude']==34.01
        return httpx.Response(200,json={'routes':[{'distanceMeters':6200,'duration':'900s'}]})
    monkeypatch.setattr(maps.httpx,'AsyncClient',lambda **kw:original(transport=httpx.MockTransport(handler),**kw))
    result=client.post('/api/route',headers=requester,json={'hospital_id':1,'latitude':34,'longitude':71.5})
    assert result.status_code==200 and result.json()['distance_km']==6.2 and result.json()['minutes']==15
    assert 'test-server-key' not in client.get('/api/map-config').text

def test_account_deactivation_clears_coordinates(client,scenario):
    admin,staff,requester,donor,rid=scenario
    payload={'password':PASSWORD,'confirmed':True}
    assert client.post('/api/me/deactivate',headers=donor,json=payload).status_code==409
    assert client.post(f'/api/requests/{rid}/respond',headers=donor,json={'decision':'withdrawn'}).status_code==200
    assert client.post('/api/me/deactivate',headers=donor,json=payload).status_code==200
    assert client.get('/api/me',headers=donor).status_code==401
    with database.db() as conn:
        row=conn.execute("SELECT active,latitude,available FROM users WHERE email='volunteer@example.test'").fetchone()
        assert row['active']==0 and row['latitude'] is None and row['available']==0

def test_scraper_client_configuration_fallback(monkeypatch):
    import asyncio
    from bloodbridge import scraper
    def unavailable(**kwargs): raise ImportError('Optional proxy transport unavailable')
    monkeypatch.setattr(scraper.httpx,'AsyncClient',unavailable)
    monkeypatch.setattr(scraper,'_cache',None)
    result=asyncio.run(scraper.fetch_resources())
    assert result['live_count']==0 and len(result['resources'])==3
    assert all(r['status']=='reference_only' for r in result['resources'])
