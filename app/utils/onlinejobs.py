"""Personal-use reader for OnlineJobs.ph's public job search.

OnlineJobs.ph's terms do not allow automated access without their permission; the project owner
chose to accept that risk for personal use. Keep it polite: honour robots.txt (Crawl-delay: 5),
read only a few pages per run, run a few times a day, and only for the accounts in ONLINEJOBS_USERS.
"""
import html
import os
import re
import time
import urllib.request
from datetime import datetime, timedelta, timezone

from django.core.cache import cache
from django.utils import timezone as dj_timezone

from ..models import OnlineJob

BASE_URL = 'https://www.onlinejobs.ph'
USER_AGENT = 'JAT-personal-job-tracker/1.0 (personal use)'
CRAWL_DELAY = 5  # seconds, from their robots.txt
PAGE_SIZE = 30
MAX_PAGES = 10
MAX_DESCRIPTION_CHARS = 12_000  # same cap as Application.job_description

# OnlineJobs.ph type -> Application.JobType
APPLICATION_TYPES = {'Full Time': 'Full-time', 'Part Time': 'Part-time', 'Gig': 'Contract'}

POST_RE = re.compile(r'<!-- Start -->(.*?)<!-- End -->', re.S)
LINK_RE = re.compile(r'href="(/jobseekers/job/[^"]*?-(\d+))"')
TITLE_RE = re.compile(r'<h4[^>]*>(.*?)<span', re.S)
TYPE_RE = re.compile(r'<span class="badge [^"]*">([^<]+)</span>')
POSTED_RE = re.compile(r'data-temp-2="([^"]+)"')  # UTC; data-temp is Manila time
PAY_RE = re.compile(r'<dd class="col">(.*?)</dd>', re.S)
DESC_RE = re.compile(r'<div class="desc[^"]*">(.*?)(?:<a [^>]*>See More</a>)?\s*</div>', re.S)
SKILL_RE = re.compile(r"<a href='/jobseekers/search/c/[^']*' class='badge'>([^<]+)</a>")
FULL_DESC_RE = re.compile(r'<p id="job-description"[^>]*>(.*?)</p>', re.S)


def allowed(user):
    """Only the owner's accounts see these jobs, so the deployed site does not republish them."""
    emails = {e.strip().lower() for e in os.getenv('ONLINEJOBS_USERS', '').split(',') if e.strip()}
    return bool(user and user.is_authenticated and user.email.lower() in emails)


def to_text(fragment):
    text = re.sub(r'<br\s*/?>\s*?\n?', '\n', fragment or '')  # their HTML puts a newline after each <br />
    text = html.unescape(re.sub(r'<[^>]+>', '', text)).replace('\xa0', ' ').replace('…', '...')
    text = re.sub(r'[ \t]+', ' ', text)
    return re.sub(r'\n\s*\n+', '\n\n', text).strip()


def _polite_get(url):
    """GET one page, waiting so no two requests (from any user) are closer than CRAWL_DELAY.
    shortcut: the wait is tracked in the per-process cache, fine for one Render instance."""
    last = cache.get('onlinejobs-last-request', 0)
    wait = last + CRAWL_DELAY - time.time()
    if wait > 0:
        time.sleep(wait)
    cache.set('onlinejobs-last-request', time.time(), 60)
    request = urllib.request.Request(url, headers={'User-Agent': USER_AGENT})
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.read().decode('utf-8', errors='replace')


def parse_search_page(page_html):
    jobs = []
    for block in POST_RE.findall(page_html):
        link, title, posted = LINK_RE.search(block), TITLE_RE.search(block), POSTED_RE.search(block)
        if not (link and title and posted):
            continue
        job_type, pay, desc = TYPE_RE.search(block), PAY_RE.search(block), DESC_RE.search(block)
        jobs.append({
            'external_id': link.group(2),
            'title': to_text(title.group(1))[:300],
            'job_type': job_type.group(1).strip() if job_type else '',
            'salary_text': to_text(pay.group(1))[:100] if pay else '',
            'snippet': to_text(desc.group(1)) if desc else '',
            'skills': [to_text(s) for s in SKILL_RE.findall(block) if s.strip()][:10],
            'url': BASE_URL + link.group(1),
            'posted_at': datetime.strptime(posted.group(1), '%Y-%m-%d %H:%M:%S').replace(tzinfo=timezone.utc),
        })
    return jobs


def crawl(pages=3):
    """Read the newest `pages` search pages and upsert them. Returns how many jobs were saved."""
    saved = 0
    for page in range(min(pages, MAX_PAGES)):
        url = f'{BASE_URL}/jobseekers/jobsearch' + (f'/{page * PAGE_SIZE}' if page else '')
        jobs = parse_search_page(_polite_get(url))
        if not jobs:
            break
        for job in jobs:
            OnlineJob.objects.update_or_create(external_id=job.pop('external_id'), defaults=job)
            saved += 1
    return saved


def fetch_description(url):
    """The full posting text, read once when the user adds the job. '' if it cannot be read."""
    if not url.startswith(BASE_URL + '/jobseekers/job/'):
        return ''
    match = FULL_DESC_RE.search(_polite_get(url))
    return to_text(match.group(1))[:MAX_DESCRIPTION_CHARS] if match else ''


def prune(days=30):
    return OnlineJob.objects.filter(posted_at__lt=dj_timezone.now() - timedelta(days=days)).delete()[0]
