import asyncio
from urllib.robotparser import RobotFileParser
from datetime import datetime, timedelta, timezone
import httpx
import pytest
from fastapi.testclient import TestClient
from bloodbridge.api import app
from bloodbridge import database, config, scraper
from bloodbridge.security import hash_password
from bloodbridge.location import distance_km

PASSWORD='TestOnly123!'
@pytest.fixture
def client(tmp_path,monkeypatch):
    from bloodbridge.limits import limiter
    with limiter.lock: limiter.entries.clear()
    monkeypatch.setattr(database,'DATABASE',tmp_path/'test.db')
    monkeypatch.setattr(database,'DATABASE_URL','')
    monkeypatch.setattr(config,'EMAIL_ENABLED',False)
    monkeypatch.setattr(config,'REQUIRE_EMAIL',False)
    with TestClient(app) as client: yield client

def login(client,email,password=PASSWORD):
    r=client.post('/api/login',json={'email':email,'password':password});assert r.status_code==200,r.text
    return {'Authorization':'Bearer '+r.json()['token']}

def register(client,email,role='donor',city='Peshawar',group='O+'):
    r=client.post('/api/register',json={'name':email.split('@')[0],'email':email,'password':PASSWORD,'role':role,'city':city,'blood_group':group if role=='donor' else None})
    assert r.status_code==201,r.text
    return login(client,email)

def add_admin(client):
    with database.db() as conn:
        conn.execute("INSERT INTO users(name,email,password,role,city) VALUES(?,?,?,'admin','Admin')",('Admin','admin@example.test',hash_password(PASSWORD)))
    return login(client,'admin@example.test')

def add_hospital(client,admin):
    payload={'name':'Test-only Hospital','city':'Peshawar','contact':'Test contact','latitude':34.01,'longitude':71.55,'staff_name':'Test Staff','email':'staff@example.test','password':PASSWORD+'2','confirmed':True,'authorization_reference':'TEST-AUTHORIZATION'}
    r=client.post('/api/admin/hospitals',headers=admin,json=payload);assert r.status_code==201,r.text
    return login(client,payload['email'],payload['password'])

def profile(client,headers,lat=34.02,lon=71.56,city='Peshawar',available=True,group='O+'):
    return client.patch('/api/me',headers=headers,json={'city':city,'blood_group':group,'available':available,'latitude':lat,'longitude':lon,'last_donation':None})

def request(client,requester):
    r=client.post('/api/requests',headers=requester,json={'hospital_reference':'REF-TEST-001','hospital_id':1,'blood_group':'O+','units':2,'urgency':'urgent'});assert r.status_code==201,r.text;return r.json()['id']

def approve(client,hospital,rid):
    return client.post(f'/api/requests/{rid}/verify',headers=hospital,json={'decision':'approve','note':'Test review','urgency':'urgent'})

def test_empty_start(client):
    assert client.get('/api/hospitals').json()==[]
    with database.db() as conn: assert conn.execute('SELECT COUNT(*) FROM users').fetchone()[0]==0
    assert client.post('/api/login',json={'email':'donor@demo.test','password':'Demo12345!'}).status_code==401

def test_full_workflow(client):
    admin=add_admin(client);staff=add_hospital(client,admin)
    requester=register(client,'requester@example.test','requester')
    donor=register(client,'nearby@example.test',city='Another city')
    far=register(client,'faraway@example.test')
    wrong=register(client,'wrong@example.test',group='A+')
    fallback=register(client,'fallback@example.test')
    assert profile(client,donor,city='Another city').status_code==200
    assert profile(client,far,lat=24.9,lon=67.1).status_code==200
    assert profile(client,wrong,group='A+').status_code==200
    assert profile(client,fallback,lat=None,lon=None,available=False).status_code==200
    rid=request(client,requester)
    assert client.get('/api/requests',headers=donor).json()==[]
    assert client.post('/api/requests',headers=requester,json={'hospital_reference':'REF-TEST-001','hospital_id':1,'blood_group':'O+','units':2,'urgency':'urgent'}).status_code==409
    assert approve(client,requester,rid).status_code==403
    assert approve(client,staff,rid).status_code==200
    assert client.get('/api/requests',headers=far).json()==[]
    assert client.get('/api/requests',headers=wrong).json()==[]
    row=client.get('/api/requests',headers=donor).json()[0]
    assert row['distance_km']<5 and row['contact'] is None and 'latitude' not in row and 'hospital_reference' not in row
    assert client.get('/api/requests',headers=fallback).json()[0]['distance_km'] is None
    assert client.post(f'/api/requests/{rid}/respond',headers=fallback,json={'decision':'pledged'}).status_code==409
    assert client.get('/api/notifications',headers=donor).json()
    for _ in range(2): assert client.post(f'/api/requests/{rid}/respond',headers=donor,json={'decision':'pledged'}).status_code==200
    assert client.get('/api/requests',headers=donor).json()[0]['contact']=='Test contact'
    row=client.get('/api/requests',headers=requester).json()[0]
    assert row['pledges']==1 and row['received']==0 and row['match_count']==1
    assert client.post(f'/api/requests/{rid}/receive',headers=staff,json={'units':3}).status_code==409
    for _ in range(2): assert client.post(f'/api/requests/{rid}/receive',headers=staff,json={'units':1}).status_code==200
    assert client.get('/api/requests',headers=requester).json()[0]['status']=='fulfilled'
    assert client.get('/api/me/activity',headers=donor).json()[0]['request_status']=='fulfilled'
    assert client.post(f'/api/requests/{rid}/receive',headers=staff,json={'units':1}).status_code==409
    assert 'latitude' not in client.get('/api/admin/users',headers=admin).json()[0]

def test_auth_validation_and_persistence(client):
    donor=register(client,'donor@example.test')
    assert client.post('/api/register',json={'name':'Test','email':'donor@example.test','password':PASSWORD,'role':'donor','city':'Peshawar','blood_group':'O+'}).status_code==409
    assert client.post('/api/register',json={'name':'Test','email':'other@example.test','password':PASSWORD,'role':'admin','city':'Peshawar'}).status_code==422
    assert profile(client,donor,lat=999).status_code==422
    assert profile(client,donor,lat=34,lon=None).status_code==422
    assert profile(client,donor,lat=34.012345,lon=71.56789).status_code==200
    assert client.get('/api/me',headers=donor).json()['latitude']==34.01
    assert client.get('/api/admin/users',headers=donor).status_code==403
    assert client.post('/api/logout',headers=donor).status_code==200
    assert client.get('/api/me',headers=donor).status_code==401
    assert client.get('/api/me',headers=login(client,'donor@example.test')).json()['available']==1

def test_hospital_onboarding_authorization(client):
    user=register(client,'normal@example.test')
    admin=add_admin(client)
    data={'name':'Test Hospital','city':'Peshawar','contact':'Test contact','latitude':34,'longitude':71.5,'staff_name':'Test Staff','email':'staff@example.test','password':'TestPassword1234','confirmed':True,'authorization_reference':'TEST-AUTHORIZATION'}
    assert client.post('/api/admin/hospitals',headers=user,json=data).status_code==403
    assert client.post('/api/admin/hospitals',headers=admin,json={**data,'confirmed':False}).status_code==422
    assert client.post('/api/admin/hospitals',headers=admin,json=data).status_code==201
    assert client.post('/api/admin/hospitals',headers=admin,json=data).status_code==409
    assert len(client.get('/api/hospitals').json())==1

def test_email_verify_and_reset(client,monkeypatch):
    monkeypatch.setattr(config,'EMAIL_ENABLED',True)
    monkeypatch.setattr(config,'REQUIRE_EMAIL',True)
    payload={'name':'Real registration','email':'verify@example.test','password':PASSWORD,'role':'donor','city':'Peshawar','blood_group':'O+'}
    assert client.post('/api/register',json=payload).status_code==201
    assert client.post('/api/login',json={'email':payload['email'],'password':PASSWORD}).status_code==403
    with database.db() as conn:
        body=conn.execute('SELECT body FROM email_outbox ORDER BY id DESC').fetchone()[0]
    token=body.split('#verify=')[1].split()[0]
    assert client.post('/api/email/verify',json={'token':token}).status_code==200
    assert client.post('/api/email/verify',json={'token':token}).status_code==400
    headers=login(client,payload['email'])
    assert client.post('/api/password/forgot',json={'email':payload['email']}).status_code==200
    with database.db() as conn: body=conn.execute('SELECT body FROM email_outbox ORDER BY id DESC').fetchone()[0]
    token=body.split('#reset=')[1].split()[0]
    assert client.post('/api/password/reset',json={'token':token,'password':'NewPassword123!'}).status_code==200
    assert client.get('/api/me',headers=headers).status_code==401
    login(client,payload['email'],'NewPassword123!')

def test_disabled_account(client):
    admin=add_admin(client); donor=register(client,'disabled@example.test')
    uid=client.get('/api/me',headers=donor).json()['id']
    assert client.patch(f'/api/admin/users/{uid}',headers=admin,json={'active':False}).status_code==200
    assert client.get('/api/me',headers=donor).status_code==401

def test_cancel_and_expire(client):
    admin=add_admin(client);staff=add_hospital(client,admin);requester=register(client,'requester@example.test','requester')
    rid=request(client,requester);assert client.post(f'/api/requests/{rid}/cancel',headers=requester).status_code==200
    other=request(client,requester)
    with database.db() as conn: conn.execute('UPDATE requests SET expires_at=? WHERE id=?',((datetime.now(timezone.utc)-timedelta(days=1)).isoformat(),other))
    assert {r['id']:r['status'] for r in client.get('/api/requests',headers=requester).json()}=={rid:'cancelled',other:'expired'}

def test_distance_and_scraper():
    assert distance_km(34,71,34,71)==0
    assert 110<distance_km(0,0,1,0)<112
    assert scraper.extract_metadata('<h1>Public topic</h1><h2>First</h2><h2>First</h2>')['headings']==['First']
    with pytest.raises(ValueError): scraper.extract_metadata('<html></html>')
    async def run():
        def handler(req): return httpx.Response(200,text='<h1>Public topic</h1>') if req.url.path=='/allowed' else httpx.Response(503)
        robots=RobotFileParser();robots.parse(['User-agent: *','Disallow: /private'])
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            results=await asyncio.gather(*(scraper.fetch_source(client,(x,'https://www.who.int/'+x),robots,asyncio.Semaphore(3)) for x in ['allowed','missing','private']))
        assert [r['status'] for r in results]==['live','reference_only','reference_only']
    asyncio.run(run())

def test_static_and_api(client):
    assert 'Every drop' in client.get('/').text
    for path in ['/static/app.js','/static/style.css','/favicon.ico','/docs']: assert client.get(path).status_code==200
    assert '/api/admin/hospitals' in client.get('/openapi.json').json()['paths']
