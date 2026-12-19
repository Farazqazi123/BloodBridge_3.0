"""Create the first administrator interactively; no default credentials."""
import argparse
from getpass import getpass
from bloodbridge.database import db,init_db
from bloodbridge.security import hash_password
from bloodbridge.models import Register
from bloodbridge import config
from bloodbridge.api import issue_email_token

def create_admin():
    name=input('Administrator full name: ').strip()
    email=Register.validate_email(input('Administrator email: ').strip())
    password=getpass('Password (minimum 12 characters): ')
    if len(password)<12 or len(password)>128 or password!=getpass('Confirm password: '):
        raise SystemExit('Password length or confirmation invalid.')
    if not 2<=len(name)<=60: raise SystemExit('Invalid name.')
    hashed=hash_password(password)
    init_db()
    with db() as conn:
        if conn.execute('SELECT id FROM users WHERE email=?',(email,)).fetchone(): raise SystemExit('Email already exists.')
        conn.execute("INSERT INTO users(name,email,password,role,city) VALUES(?,?,?,'admin','Administration')",(name,email,hashed))
        if config.EMAIL_ENABLED: issue_email_token(conn,conn.execute('SELECT id,email FROM users WHERE email=?',(email,)).fetchone(),'verify')
    print('Administrator created. '+('Check email after server starts.' if config.EMAIL_ENABLED else 'Sign in with your own credentials.'))

def backup_database():
    """SQLite online-backup API; creates a new private local snapshot."""
    import sqlite3
    from datetime import datetime,timezone
    if config.DATABASE_URL: raise SystemExit('Use PostgreSQL backup tooling for that configuration.')
    source=config.DATABASE
    if not source.exists(): raise SystemExit('No database exists yet.')
    folder=config.ROOT/'backups';folder.mkdir(exist_ok=True)
    target=folder/('bloodbridge-'+datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S-%f')+'.db')
    with sqlite3.connect(source) as origin,sqlite3.connect(target) as dest: origin.backup(dest)
    try: target.chmod(0o600)
    except OSError: pass
    print('Backup saved:',target,'— contains private data; protect it.')

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('command',choices=['create-admin','init-db','backup']);args=parser.parse_args()
    if args.command=='create-admin': create_admin()
    elif args.command=='backup': backup_database()
    else: init_db();print('Database initialized.')
