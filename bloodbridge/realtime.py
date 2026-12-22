"""Authenticated WebSocket updates and periodic expiry maintenance."""
import asyncio
from threading import Lock
from time import monotonic
from contextlib import suppress
from fastapi import WebSocket, WebSocketDisconnect
from .database import db, now
from .security import token_hash
from . import config, services

def notification_counts(conn, user_id):
    row = conn.execute(
        'SELECT COALESCE(MAX(id),0) AS latest, COUNT(CASE WHEN is_read=0 THEN 1 END) AS unread FROM notifications WHERE user_id=?',
        (user_id,),
    ).fetchone()
    return dict(row)

def snapshot(token):
    if not isinstance(token,str) or not 20<=len(token)<=128: return None
    with db() as conn:
        user=conn.execute('''SELECT u.id,u.email_verified FROM sessions s JOIN users u ON u.id=s.user_id
            WHERE token_hash=? AND expires_at>? AND active=1''',(token_hash(token),now())).fetchone()
        if not user or (config.REQUIRE_EMAIL and not user['email_verified']): return None
        if config.SERVERLESS:
            services.expire_requests(conn)
        return notification_counts(conn, user['id'])

async def notifications_socket(websocket:WebSocket):
    # Reject cross-origin browsers. Token is sent in the first message, not a URL.
    origin=websocket.headers.get('origin')
    scheme='https' if websocket.url.scheme=='wss' else 'http'
    if origin and origin!=f'{scheme}://{websocket.headers.get("host")}':
        await websocket.close(code=1008)
        return
    await websocket.accept()
    try:
        auth=await asyncio.wait_for(websocket.receive_json(),timeout=8)
        token=auth.get('token') if isinstance(auth,dict) else None
        previous=None
        while True:
            current=await asyncio.to_thread(snapshot,token)
            if current is None:
                await websocket.close(code=1008)
                return
            if current!=previous:
                await websocket.send_json({'type':'notifications',**current})
                previous=current
            try:
                await asyncio.wait_for(websocket.receive_text(),timeout=2)
            except asyncio.TimeoutError:
                pass
    except (WebSocketDisconnect,asyncio.TimeoutError,ValueError,RuntimeError):
        with suppress(RuntimeError): await websocket.close(code=1000)

def expire_once():
    with db() as conn:
        services.expire_requests(conn)
        conn.execute('DELETE FROM sessions WHERE expires_at<=?',(now(),))
        conn.execute('DELETE FROM email_tokens WHERE expires_at<=?',(now(),))

_maintenance_lock = Lock()
_last_maintenance = None

def run_due_maintenance():
    """Perform expiry at most every 30 seconds per warm function instance.

    No task is started after returning a response. The database transaction
    serializes maintenance across concurrent instances; expired requests are
    also checked inside their own business operations.
    """
    global _last_maintenance
    with _maintenance_lock:
        if _last_maintenance is not None and monotonic() - _last_maintenance < 30:
            return
        expire_once()
        _last_maintenance = monotonic()

async def expiry_worker():
    import logging
    while True:
        try:
            await asyncio.to_thread(expire_once)
        except Exception:
            logging.getLogger(__name__).exception('Expiry maintenance failed.')
        await asyncio.sleep(30)
