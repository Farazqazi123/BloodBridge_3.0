"""Deployment-specific regressions; run with python -m unittest discover -s tests -p test_vercel.py."""
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from fastapi.testclient import TestClient
from bloodbridge import config, database, realtime
from bloodbridge.api import app
from bloodbridge.security import hash_password

class DeploymentTests(unittest.TestCase):
    def test_serverless_fails_closed_without_postgres(self):
        with patch.object(config, 'SERVERLESS', True), patch.object(config, 'DATABASE_URL', ''):
            with self.assertRaisesRegex(RuntimeError, 'PostgreSQL'):
                config.validate_runtime()
            with patch.object(database, 'DATABASE_URL', ''):
                with self.assertRaisesRegex(RuntimeError, 'SQLite'):
                    with database.db():
                        pass

    def test_optional_smtp_requires_worker(self):
        with patch.object(config, 'SERVERLESS', True), patch.object(config, 'DATABASE_URL', 'postgresql://example.invalid/demo'), patch.object(config, 'EMAIL_ENABLED', True):
            with self.assertRaisesRegex(RuntimeError, 'SMTP'):
                config.validate_runtime()

    def test_on_demand_maintenance(self):
        with patch.object(realtime, '_last_maintenance', None), patch.object(realtime, 'monotonic', side_effect=[0, 15, 40, 40]), patch.object(realtime, 'expire_once') as expire:
            realtime.run_due_maintenance()
            realtime.run_due_maintenance()
            realtime.run_due_maintenance()
            self.assertEqual(expire.call_count, 2)

    def test_local_workflow_and_notification_pulse(self):
        with TemporaryDirectory() as folder, patch.object(database, 'DATABASE', Path(folder)/'test.db'), patch.object(database, 'DATABASE_URL', ''), patch.object(config, 'DATABASE_URL', ''), patch.object(config, 'SERVERLESS', False), patch.object(config, 'EMAIL_ENABLED', False), patch.object(config, 'REQUIRE_EMAIL', False), TestClient(app) as client:
            self.assertEqual(client.get('/').status_code, 200)
            self.assertEqual(client.get('/static/features.js').status_code, 200)
            self.assertEqual(client.get('/api/health').json()['notification_transport'], 'websocket')
            self.assertEqual(client.get('/api/notifications/pulse').status_code, 401)
            password='TestOnlyPassword123'
            with database.db() as conn:
                conn.execute("INSERT INTO users(name,email,password,role,city) VALUES(?,?,?,'admin','Test')",('Synthetic Admin','admin@example.test',hash_password(password)))
            def login(email):
                r=client.post('/api/login',json={'email':email,'password':password})
                self.assertEqual(r.status_code,200,r.text)
                return {'Authorization':'Bearer '+r.json()['token']}
            admin=login('admin@example.test')
            r=client.post('/api/admin/hospitals',headers=admin,json={'name':'Synthetic Test Hospital','city':'Peshawar','contact':'Test contact','latitude':34,'longitude':71.55,'staff_name':'Synthetic Staff','email':'staff@example.test','password':password,'confirmed':True,'authorization_reference':'TEST-ONLY'})
            self.assertEqual(r.status_code,201,r.text)
            for role in ('donor','requester'):
                r=client.post('/api/register', json={'name':'Test '+role,'email':role+'@example.test','password':password,'role':role,'city':'Peshawar','blood_group':'O+' if role=='donor' else None})
                self.assertEqual(r.status_code,201,r.text)
            donor,requester,staff=login('donor@example.test'),login('requester@example.test'),login('staff@example.test')
            r=client.patch('/api/me',headers=donor,json={'city':'Peshawar','blood_group':'O+','available':True,'latitude':34,'longitude':71.55,'last_donation':None})
            self.assertEqual(r.status_code,200,r.text)
            h=client.get('/api/hospitals').json()[0]
            r=client.post('/api/requests',headers=requester,json={'hospital_reference':'TEST-001','hospital_id':h['id'],'blood_group':'O+','units':1,'urgency':'urgent'})
            self.assertEqual(r.status_code,201,r.text)
            rid=r.json()['id']
            r=client.post(f'/api/requests/{rid}/verify',headers=staff,json={'decision':'approve','note':'Test only','urgency':'urgent'})
            self.assertEqual(r.status_code,200,r.text)
            self.assertEqual(client.get('/api/requests',headers=donor).json()[0]['id'],rid)
            pulse=client.get('/api/notifications/pulse',headers=donor)
            self.assertEqual(pulse.status_code,200,pulse.text)
            self.assertGreaterEqual(pulse.json()['unread'],1)
            with client.websocket_connect('/ws/notifications') as ws:
                ws.send_json({'token':donor['Authorization'].split()[1]})
                self.assertEqual(ws.receive_json()['unread'],pulse.json()['unread'])
            self.assertEqual(client.post('/api/notifications/read',headers=donor).status_code,200)
            self.assertEqual(client.get('/api/notifications/pulse',headers=donor).json()['unread'],0)

if __name__ == '__main__':
    unittest.main()
