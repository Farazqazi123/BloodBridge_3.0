"""Environment configuration. Never commit real credentials."""
import os
from pathlib import Path
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / '.env')
DATABASE = Path(os.getenv('BLOODBRIDGE_DB', str(ROOT / 'data' / 'bloodbridge_v3.db')))
# Vercel sets VERCEL=1 at runtime. Explicit mode also supports local cloud testing.
SERVERLESS = os.getenv('VERCEL') == '1' or os.getenv('BLOODBRIDGE_SERVERLESS', '').lower() == 'true'
# Vercel Marketplace may attach a database with the configured HELLO_ prefix.
DATABASE_URL = os.getenv('DATABASE_URL', '').strip()
if SERVERLESS and not DATABASE_URL:
    DATABASE_URL = os.getenv('HELLO_DATABASE_URL', '').strip()

BLOOD_GROUPS = ('A+', 'A-', 'B+', 'B-', 'AB+', 'AB-', 'O+', 'O-')
BASE_URL = os.getenv('BASE_URL', 'http://127.0.0.1:8000').rstrip('/')
SMTP_HOST = os.getenv('SMTP_HOST', '')
SMTP_PORT = int(os.getenv('SMTP_PORT', '587'))
SMTP_USER = os.getenv('SMTP_USER', '')
SMTP_PASSWORD = os.getenv('SMTP_PASSWORD', '')
SMTP_FROM = os.getenv('SMTP_FROM', SMTP_USER)
EMAIL_ENABLED = bool(SMTP_HOST and SMTP_FROM)
REQUIRE_EMAIL = os.getenv('REQUIRE_EMAIL_VERIFICATION', 'false').lower() == 'true'
MATCH_RADIUS_KM = 30

# Browser-restricted key for Maps JS; a separate server-restricted key for Routes.
GOOGLE_MAPS_BROWSER_KEY = os.getenv('GOOGLE_MAPS_BROWSER_KEY', '').strip()
GOOGLE_MAP_ID = os.getenv('GOOGLE_MAP_ID', 'DEMO_MAP_ID').strip()
GOOGLE_ROUTES_SERVER_KEY = os.getenv('GOOGLE_ROUTES_SERVER_KEY', '').strip()

def validate_runtime():
    if SERVERLESS:
        if not DATABASE_URL.startswith(('postgresql://', 'postgres://')):
            raise RuntimeError('Serverless mode requires a hosted PostgreSQL DATABASE_URL.')
        if EMAIL_ENABLED or REQUIRE_EMAIL:
            raise RuntimeError('SMTP worker is not supported in serverless mode. Disable email settings for the classroom demo.')
    elif REQUIRE_EMAIL and not EMAIL_ENABLED:
        raise RuntimeError('Email verification requires SMTP configuration.')
