import time
from datetime import datetime, timezone
from unittest.mock import patch

from django.core.cache import cache
from rest_framework import status
from rest_framework.test import APIClient, APITestCase

from app.models import Application, OnlineJob, User
from app.utils import onlinejobs

SEARCH_PAGE = '''
<p class="fs-12">Displaying 30 out of 240 jobs</p>
<!-- Start -->
<a href="/jobseekers/job/marketing-manager-1712849" style="text-decoration: none;color:inherit;">
    <div class="jobpost-cat-box latest-job-post card-hover-default">
        <dl class="row fs-14 d-flex justify-content-between"><dt class="col">
            <h4 class="fs-16 fw-700">Marketing Manager            <span class="badge full-time mt-md-0">Full Time</span>            </h4>
        </dt></dl>
        <p class="fs-13 mb-0" data-temp="2026-12-10 20:52:06" data-temp-2="2026-12-10 12:52:06"><em>Posted on 2026-12-10 20:52:06</em></p>
        <dl class="row fs-14 no-gutters"><dt class="col-auto text-center"><i class="icon"></i></dt>
        <dd class="col">$17/hour</dd></dl>
        <div class="desc fs-14 d-none d-sm-block">
        About Starbond<br />
<br />
Growth &amp; retention&#8230; <a href="/jobseekers/job/marketing-manager-1712849" target="_blank">See More</a>
        </div>
        <div class="job-tag">
            <a href='/jobseekers/search/c/marketing' class='badge'>Marketing</a><a href='/jobseekers/search/c/' class='badge'></a>        </div>
    </div>
</a>
<!-- End -->
<!-- Start --><a href="/broken">no job here</a><!-- End -->
'''
JOB_PAGE = '<p id="job-description" class="job-description" data-jobid="1712849" >Full text<br />\nwith details &amp; more</p>'


def make_job(**overrides):
    data = {'external_id': '1', 'title': 'Virtual Assistant', 'job_type': 'Part Time', 'salary_text': '$500/month',
            'snippet': 'Inbox and calendar', 'skills': ['Email Management'],
            'url': 'https://www.onlinejobs.ph/jobseekers/job/virtual-assistant-1',
            'posted_at': datetime(2026, 12, 1, tzinfo=timezone.utc)}
    data.update(overrides)
    return OnlineJob.objects.create(**data)


class OnlineJobsParserTests(APITestCase):
    def test_parse_search_page(self):
        jobs = onlinejobs.parse_search_page(SEARCH_PAGE)

        self.assertEqual(len(jobs), 1)  # the block without a job link is skipped
        job = jobs[0]
        self.assertEqual(job['external_id'], '1712849')
        self.assertEqual(job['title'], 'Marketing Manager')
        self.assertEqual(job['job_type'], 'Full Time')
        self.assertEqual(job['salary_text'], '$17/hour')
        self.assertEqual(job['snippet'], 'About Starbond\n\nGrowth & retention...')
        self.assertEqual(job['skills'], ['Marketing'])
        self.assertEqual(job['url'], 'https://www.onlinejobs.ph/jobseekers/job/marketing-manager-1712849')
        self.assertEqual(job['posted_at'], datetime(2026, 12, 10, 12, 52, 6, tzinfo=timezone.utc))

    def test_crawl_upserts_and_stops_at_an_empty_page(self):
        pages = iter([SEARCH_PAGE, SEARCH_PAGE, ''])
        with patch.object(onlinejobs, '_polite_get', side_effect=lambda url: next(pages)) as get:
            onlinejobs.crawl(pages=5)

        self.assertEqual(get.call_count, 3)
        self.assertEqual(get.call_args_list[1][0][0], 'https://www.onlinejobs.ph/jobseekers/jobsearch/30')
        self.assertEqual(OnlineJob.objects.count(), 1)

    def test_requests_are_spaced_by_the_crawl_delay(self):
        response = type('R', (), {'read': lambda self: b'ok', '__enter__': lambda self: self, '__exit__': lambda self, *a: None})()
        cache.set('onlinejobs-last-request', time.time() - 2, 60)  # the last request was 2 s ago
        with patch.object(onlinejobs.urllib.request, 'urlopen', return_value=response), patch.object(onlinejobs.time, 'sleep') as sleep:
            onlinejobs._polite_get('https://www.onlinejobs.ph/a')

        self.assertAlmostEqual(sleep.call_args[0][0], 3, delta=0.5)

    def test_fetch_description_only_reads_job_pages(self):
        with patch.object(onlinejobs, '_polite_get', return_value=JOB_PAGE) as get:
            self.assertEqual(onlinejobs.fetch_description('https://evil.example.com/x'), '')
            text = onlinejobs.fetch_description('https://www.onlinejobs.ph/jobseekers/job/x-1')

        self.assertEqual(get.call_count, 1)
        self.assertEqual(text, 'Full text\nwith details & more')


class OnlineJobAPITests(APITestCase):
    url = '/api/jobs/onlinejobs/'

    def setUp(self):
        OnlineJob.objects.all().delete()
        Application.objects.all().delete()
        User.objects.all().delete()
        self.owner = User.objects.create_user(username='owner', email='Owner@example.com', password='pass12345')
        self.stranger = User.objects.create_user(username='stranger', email='stranger@example.com', password='pass12345')
        self.client = APIClient()
        self.client.force_authenticate(user=self.owner)
        env = patch.dict('os.environ', {'ONLINEJOBS_USERS': 'owner@example.com, someone@example.com'})
        env.start()
        self.addCleanup(env.stop)
        self.va = make_job()
        self.dev = make_job(external_id='2', title='Django Developer', job_type='Full Time', skills=['Python'], snippet='Build APIs',
                            url='https://www.onlinejobs.ph/jobseekers/job/django-developer-2',
                            posted_at=datetime(2026, 12, 2, tzinfo=timezone.utc))

    def test_only_listed_accounts_can_see_the_jobs(self):
        self.client.force_authenticate(user=self.stranger)

        self.assertEqual(self.client.get(self.url).status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(self.client.post(f'{self.url}{self.va.id}/track/').status_code, status.HTTP_403_FORBIDDEN)

    def test_requires_login(self):
        self.client.force_authenticate(user=None)

        self.assertIn(self.client.get(self.url).status_code, (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN))

    def test_list_newest_first_with_filters(self):
        def titles(**params):
            return [j['title'] for j in self.client.get(self.url, params).data['data']['results']]

        self.assertEqual(titles(), ['Django Developer', 'Virtual Assistant'])
        self.assertEqual(titles(search='python'), ['Django Developer'])
        self.assertEqual(titles(search='calendar'), ['Virtual Assistant'])
        self.assertEqual(titles(job_type='Part Time'), ['Virtual Assistant'])

    def test_track_saves_the_full_posting(self):
        with patch.object(onlinejobs, 'fetch_description', return_value='The whole posting') as fetch:
            response = self.client.post(f'{self.url}{self.va.id}/track/')

        app = Application.objects.get(user=self.owner)
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        fetch.assert_called_once_with(self.va.url)
        self.assertEqual(app.job_description, 'The whole posting')
        self.assertEqual(app.company, 'OnlineJobs.ph employer')
        self.assertEqual(app.job_type, 'Part-time')
        self.assertEqual(app.job_url, self.va.url)
        listed = {j['id']: j['applicationId'] for j in self.client.get(self.url).data['data']['results']}
        self.assertEqual(listed[self.va.id], app.id)

    def test_track_falls_back_to_the_excerpt_when_the_page_cannot_be_read(self):
        with patch.object(onlinejobs, 'fetch_description', side_effect=OSError('down')):
            self.client.post(f'{self.url}{self.va.id}/track/')

        self.assertEqual(Application.objects.get(user=self.owner).job_description, 'Inbox and calendar')

    def test_track_twice_does_not_fetch_or_duplicate(self):
        with patch.object(onlinejobs, 'fetch_description', return_value='text') as fetch:
            self.client.post(f'{self.url}{self.va.id}/track/')
            second = self.client.post(f'{self.url}{self.va.id}/track/')

        self.assertEqual(second.status_code, status.HTTP_200_OK)
        self.assertEqual(fetch.call_count, 1)
        self.assertEqual(Application.objects.filter(user=self.owner).count(), 1)

    def test_unknown_job_is_404(self):
        self.assertEqual(self.client.post(f'{self.url}99999/track/').status_code, status.HTTP_404_NOT_FOUND)
