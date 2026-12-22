"""Concurrent, bounded scraping of allowlisted public educational pages only."""
import asyncio
import time
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser
import httpx

SOURCES = (
    ('Blood safety and availability', 'https://www.who.int/news-room/fact-sheets/detail/blood-safety-and-availability'),
    ('Blood transfusion safety', 'https://www.who.int/health-topics/blood-transfusion-safety'),
    ('Voluntary blood donation', 'https://www.who.int/teams/health-product-policy-and-standards/standards-and-specifications/blood-and-products-of-human-origin/quality-and-safety/voluntary-donation'),
)
AGENT = 'BloodBridge/3.0'
MAX_BYTES = 2_000_000
_cache = None
_cache_time = 0
_lock = asyncio.Lock()


def extract_metadata(html):
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html, 'html.parser')
    title = soup.find('h1') or soup.find('title')
    if not title or not title.get_text(' ',strip=True):
        raise ValueError('Page title missing')
    headings = [node.get_text(' ',strip=True)[:160] for node in soup.select('main h2, article h2, h2') if node.get_text(strip=True)]
    return {'title':title.get_text(' ',strip=True)[:180], 'headings':list(dict.fromkeys(headings))[:5]}


async def bounded_get(client, url):
    async with client.stream('GET',url) as response:
        response.raise_for_status()
        chunks=[]; size=0
        async for chunk in response.aiter_bytes():
            size+=len(chunk)
            if size>MAX_BYTES: raise ValueError('Response too large')
            chunks.append(chunk)
        return b''.join(chunks).decode(response.encoding or 'utf-8',errors='replace')


async def fetch_source(client, source, robots, semaphore):
    label,url=source
    fallback={'title':label,'url':url,'source':'WHO','headings':[],'status':'reference_only'}
    if robots is None or not robots.can_fetch(AGENT,url):
        return {**fallback,'note':'Robots permission unavailable or denied; page not fetched.'}
    try:
        async with semaphore:
            html=await asyncio.wait_for(bounded_get(client,url),timeout=8)
        return {**fallback,**extract_metadata(html),'status':'live','note':'Public page headings fetched.'}
    except (httpx.HTTPError, asyncio.TimeoutError, ValueError, ImportError):
        return {**fallback,'note':'Live page unavailable; official reference link retained.'}


async def fetch_resources():
    global _cache,_cache_time
    async with _lock:
        if _cache is not None and time.monotonic()-_cache_time<900:
            return {**_cache,'cached':True}
        started=time.monotonic()
        try:
            client=httpx.AsyncClient(timeout=5,follow_redirects=False,headers={'User-Agent':AGENT})
        except (ImportError,ValueError):
            resources=[{'title':label,'url':url,'source':'WHO','headings':[],'status':'reference_only','note':'HTTP client configuration unavailable; reference link retained.'} for label,url in SOURCES]
            return {'resources':resources,'cached':False,'elapsed_seconds':round(time.monotonic()-started,2),'live_count':0}
        async with client:
            robots=None
            try:
                rules=await asyncio.wait_for(bounded_get(client,'https://www.who.int/robots.txt'),timeout=6)
                robots=RobotFileParser(); robots.parse(rules.splitlines())
            except (httpx.HTTPError,asyncio.TimeoutError,ValueError):
                pass
            # Independent network requests overlap, rather than blocking in sequence.
            semaphore=asyncio.Semaphore(3)
            resources=await asyncio.gather(*(fetch_source(client,source,robots,semaphore) for source in SOURCES))
        _cache={'resources':resources,'cached':False,'elapsed_seconds':round(time.monotonic()-started,2),'live_count':sum(r['status']=='live' for r in resources)}
        _cache_time=time.monotonic()
        return _cache
