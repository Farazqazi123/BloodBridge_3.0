"""Durable optional SMTP queue. Independent messages are sent concurrently with limits."""
import asyncio
import logging
import smtplib
import ssl
from email.message import EmailMessage
from datetime import datetime, timezone
from . import config

logger = logging.getLogger(__name__)

def queue_email(conn, recipient, subject, body):
    if config.EMAIL_ENABLED:
        conn.execute('INSERT INTO email_outbox(recipient,subject,body,created_at) VALUES(?,?,?,?)',
                     (recipient, subject, body, datetime.now(timezone.utc).isoformat()))

def queue_notice(conn, user_id, message):
    if not config.EMAIL_ENABLED: return
    user = conn.execute('SELECT email,email_verified FROM users WHERE id=? AND active=1',(user_id,)).fetchone()
    if user and user['email_verified']:
        # No patient details, group, or private location in outgoing email.
        queue_email(conn, user['email'], 'BloodBridge: account notification',
                    f'You have a new notification. Sign in at {config.BASE_URL} to review it.')

def send_message(row):
    message = EmailMessage()
    message['From'], message['To'], message['Subject'] = config.SMTP_FROM, row['recipient'], row['subject']
    message.set_content(row['body'])
    context = ssl.create_default_context()
    if config.SMTP_PORT == 465:
        with smtplib.SMTP_SSL(config.SMTP_HOST, config.SMTP_PORT, timeout=12, context=context) as server:
            if config.SMTP_USER: server.login(config.SMTP_USER, config.SMTP_PASSWORD)
            server.send_message(message)
    else:
        with smtplib.SMTP(config.SMTP_HOST, config.SMTP_PORT, timeout=12) as server:
            server.starttls(context=context)
            if config.SMTP_USER: server.login(config.SMTP_USER, config.SMTP_PASSWORD)
            server.send_message(message)

def claim_batch():
    from .database import db
    with db() as conn:
        rows = [dict(r) for r in conn.execute("SELECT * FROM email_outbox WHERE status='pending' ORDER BY id LIMIT 10")]
        for row in rows: conn.execute("UPDATE email_outbox SET status='sending' WHERE id=?", (row['id'],))
        return rows

def finish(row_id, status):
    from .database import db
    with db() as conn:
        conn.execute('UPDATE email_outbox SET status=?,body=? WHERE id=?', (status, '[removed after delivery attempt]', row_id))

async def delivery_worker():
    semaphore = asyncio.Semaphore(3)
    async def deliver(row):
        async with semaphore:
            try:
                await asyncio.to_thread(send_message, row)
                status = 'sent'
            except (OSError, smtplib.SMTPException, ValueError):
                logger.warning('Email delivery failed for queue item %s', row['id'])
                status = 'failed'
            await asyncio.to_thread(finish, row['id'], status)
    while True:
        try:
            rows = await asyncio.to_thread(claim_batch)
            await asyncio.gather(*(deliver(row) for row in rows))
        except Exception:
            logger.exception('Email worker could not process queue')
        await asyncio.sleep(5)
