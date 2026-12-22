"""Persistent storage; new installations contain no users or hospitals."""
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from .config import DATABASE, DATABASE_URL
from . import config



def now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


@contextmanager
def db():
    if DATABASE_URL:
        from .postgres import postgres_db
        with postgres_db(DATABASE_URL) as connection:
            yield connection
        return
    if config.SERVERLESS:
        raise RuntimeError('SQLite is not permitted in serverless mode. Configure DATABASE_URL.')
    DATABASE.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(DATABASE, timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute('PRAGMA foreign_keys = ON')
    try:
        with connection:
            connection.execute('BEGIN IMMEDIATE')
            yield connection
    finally:
        connection.close()


def init_db():
    with db() as conn:
        conn.executescript('''
        CREATE TABLE IF NOT EXISTS users (
          id INTEGER PRIMARY KEY, name TEXT NOT NULL, email TEXT UNIQUE NOT NULL,
          password TEXT NOT NULL, role TEXT NOT NULL CHECK(role IN ('donor','requester','hospital','admin')),
          city TEXT NOT NULL, blood_group TEXT, available INTEGER NOT NULL DEFAULT 0,
          last_donation TEXT, active INTEGER NOT NULL DEFAULT 1,
          latitude REAL, longitude REAL, email_verified INTEGER NOT NULL DEFAULT 0);
        CREATE TABLE IF NOT EXISTS sessions (
          token_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id), expires_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS hospitals (
          id INTEGER PRIMARY KEY, name TEXT NOT NULL, city TEXT NOT NULL, staff_id INTEGER NOT NULL REFERENCES users(id),
          latitude REAL NOT NULL, longitude REAL NOT NULL, contact TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS requests (
          id INTEGER PRIMARY KEY, requester_id INTEGER NOT NULL REFERENCES users(id),
          hospital_id INTEGER NOT NULL REFERENCES hospitals(id), blood_group TEXT NOT NULL,
          units INTEGER NOT NULL CHECK(units BETWEEN 1 AND 10), received INTEGER NOT NULL DEFAULT 0,
          urgency TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending',
          created_at TEXT NOT NULL, expires_at TEXT NOT NULL, verification_note TEXT DEFAULT '', hospital_reference TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS responses (
          request_id INTEGER NOT NULL REFERENCES requests(id), donor_id INTEGER NOT NULL REFERENCES users(id),
          status TEXT NOT NULL, created_at TEXT NOT NULL, PRIMARY KEY(request_id, donor_id));
        CREATE TABLE IF NOT EXISTS notifications (
          id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id), message TEXT NOT NULL,
          created_at TEXT NOT NULL, is_read INTEGER NOT NULL DEFAULT 0);
        CREATE TABLE IF NOT EXISTS audit (
          id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id), action TEXT NOT NULL, created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS email_tokens (
          token_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id),
          purpose TEXT NOT NULL, expires_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS email_outbox (
          id INTEGER PRIMARY KEY, recipient TEXT NOT NULL, subject TEXT NOT NULL, body TEXT NOT NULL,
          status TEXT NOT NULL DEFAULT 'pending', created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS hospital_authorizations (
          hospital_id INTEGER PRIMARY KEY REFERENCES hospitals(id),
          confirmed_by INTEGER NOT NULL REFERENCES users(id), reference TEXT NOT NULL, created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS stock_batches (
          id INTEGER PRIMARY KEY, hospital_id INTEGER NOT NULL REFERENCES hospitals(id),
          blood_group TEXT NOT NULL, batch_ref TEXT NOT NULL,
          units INTEGER NOT NULL CHECK(units BETWEEN 0 AND 500),
          expires_on TEXT NOT NULL, updated_at TEXT NOT NULL,
          UNIQUE(hospital_id,batch_ref));
        CREATE TABLE IF NOT EXISTS appointments (
          id INTEGER PRIMARY KEY, request_id INTEGER NOT NULL REFERENCES requests(id),
          donor_id INTEGER NOT NULL REFERENCES users(id),
          scheduled_at TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending',
          created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
          UNIQUE(request_id,donor_id));
        CREATE TABLE IF NOT EXISTS donations (
          id INTEGER PRIMARY KEY, appointment_id INTEGER UNIQUE NOT NULL REFERENCES appointments(id),
          donor_id INTEGER NOT NULL REFERENCES users(id), hospital_id INTEGER NOT NULL REFERENCES hospitals(id),
          request_id INTEGER NOT NULL REFERENCES requests(id), blood_group TEXT NOT NULL,
          units INTEGER NOT NULL CHECK(units > 0), confirmed_by INTEGER NOT NULL REFERENCES users(id), confirmed_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS appointment_messages (
          id INTEGER PRIMARY KEY, appointment_id INTEGER NOT NULL REFERENCES appointments(id),
          sender_id INTEGER NOT NULL REFERENCES users(id), body TEXT NOT NULL, created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS reports (
          id INTEGER PRIMARY KEY, reporter_id INTEGER NOT NULL REFERENCES users(id),
          request_id INTEGER NOT NULL REFERENCES requests(id), reason TEXT NOT NULL,
          status TEXT NOT NULL DEFAULT 'open', created_at TEXT NOT NULL,
          UNIQUE(reporter_id,request_id));
        CREATE INDEX IF NOT EXISTS stock_hospital ON stock_batches(hospital_id,expires_on);
        CREATE INDEX IF NOT EXISTS appointment_request ON appointments(request_id,status);
        CREATE INDEX IF NOT EXISTS notification_user ON notifications(user_id,is_read);
        CREATE INDEX IF NOT EXISTS request_status ON requests(status, hospital_id);
        CREATE INDEX IF NOT EXISTS donor_match ON users(role, city, blood_group, available, active);
        ''')
