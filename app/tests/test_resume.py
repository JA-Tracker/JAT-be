from rest_framework import status
from rest_framework.test import APIClient, APITestCase

from app.models import Application, Resume, User


def make_application(user, **overrides):
    data = {'user': user, 'company': 'Acme', 'position': 'Engineer', 'applied_date': '2026-10-01'}
    data.update(overrides)
    return Application.objects.create(**data)


class ResumeAPITests(APITestCase):
    """Tests for GET/PUT /api/resume/ (the base resume)"""

    url = '/api/resume/'

    def setUp(self):
        Resume.objects.all().delete()
        Application.objects.all().delete()
        User.objects.all().delete()
        self.user = User.objects.create_user(username='owner', email='owner@example.com', password='pass12345')
        self.other = User.objects.create_user(username='other', email='other@example.com', password='pass12345')
        self.client = APIClient()

    def test_get_without_a_resume_returns_no_data(self):
        self.client.force_authenticate(user=self.user)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIsNone(response.data.get('data'))

    def test_put_creates_then_updates_one_base_resume(self):
        self.client.force_authenticate(user=self.user)

        first = self.client.put(self.url, {'content': {'resume': {'summary': 'v1'}}}, format='json')
        second = self.client.put(self.url, {'content': {'resume': {'summary': 'v2'}}}, format='json')

        self.assertEqual(first.status_code, status.HTTP_200_OK)
        self.assertEqual(second.status_code, status.HTTP_200_OK)
        self.assertEqual(first.data['data']['id'], second.data['data']['id'])
        self.assertEqual(Resume.objects.filter(user=self.user).count(), 1)
        self.assertEqual(self.client.get(self.url).data['data']['content'], {'resume': {'summary': 'v2'}})

    def test_users_only_see_their_own_base_resume(self):
        Resume.objects.create(user=self.other, content={'resume': {'summary': 'secret'}})
        self.client.force_authenticate(user=self.user)

        response = self.client.get(self.url)

        self.assertIsNone(response.data.get('data'))

    def test_content_must_be_an_object_of_reasonable_size(self):
        self.client.force_authenticate(user=self.user)
        for content in (['not', 'an', 'object'], 'text', {'big': 'x' * 200_001}):
            response = self.client.put(self.url, {'content': content}, format='json')
            self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(Resume.objects.count(), 0)

    def test_unauthenticated_request_is_rejected(self):
        response = self.client.put(self.url, {'content': {}}, format='json')

        self.assertIn(response.status_code, (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN))
        self.assertEqual(Resume.objects.count(), 0)


class ApplicationResumeAPITests(APITestCase):
    """Tests for /api/applications/{id}/resume/ (a resume tailored to one application)"""

    def setUp(self):
        Resume.objects.all().delete()
        Application.objects.all().delete()
        User.objects.all().delete()
        self.user = User.objects.create_user(username='owner', email='owner@example.com', password='pass12345')
        self.other = User.objects.create_user(username='other', email='other@example.com', password='pass12345')
        self.application = make_application(self.user, job_description='We need Django.')
        self.url = f'/api/applications/{self.application.id}/resume/'
        self.client = APIClient()

    def test_post_copies_the_base_resume(self):
        Resume.objects.create(user=self.user, content={'resume': {'summary': 'base'}})
        self.client.force_authenticate(user=self.user)

        response = self.client.post(self.url, {}, format='json')

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data['data']['applicationId'], self.application.id)
        self.assertEqual(response.data['data']['content'], {'resume': {'summary': 'base'}})
        self.assertEqual(Resume.objects.filter(user=self.user).count(), 2)

    def test_post_without_a_base_resume_starts_empty(self):
        self.client.force_authenticate(user=self.user)

        response = self.client.post(self.url, {}, format='json')

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data['data']['content'], {})

    def test_post_twice_is_rejected(self):
        self.client.force_authenticate(user=self.user)
        self.client.post(self.url, {}, format='json')

        response = self.client.post(self.url, {}, format='json')

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(Resume.objects.filter(application=self.application).count(), 1)

    def test_put_saves_and_editing_the_copy_leaves_the_base_alone(self):
        base = Resume.objects.create(user=self.user, content={'resume': {'summary': 'base'}})
        self.client.force_authenticate(user=self.user)
        self.client.post(self.url, {}, format='json')

        response = self.client.put(self.url, {'content': {'resume': {'summary': 'tailored'}}}, format='json')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(self.client.get(self.url).data['data']['content'], {'resume': {'summary': 'tailored'}})
        base.refresh_from_db()
        self.assertEqual(base.content, {'resume': {'summary': 'base'}})

    def test_delete_removes_only_the_tailored_copy(self):
        Resume.objects.create(user=self.user, content={})
        self.client.force_authenticate(user=self.user)
        self.client.post(self.url, {}, format='json')

        response = self.client.delete(self.url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertFalse(Resume.objects.filter(application=self.application).exists())
        self.assertTrue(Resume.objects.filter(user=self.user, application__isnull=True).exists())

    def test_another_users_application_is_not_found(self):
        self.client.force_authenticate(user=self.other)

        for response in (
            self.client.get(self.url),
            self.client.post(self.url, {}, format='json'),
            self.client.put(self.url, {'content': {}}, format='json'),
            self.client.delete(self.url),
        ):
            self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        self.assertEqual(Resume.objects.count(), 0)

    def test_deleting_the_application_deletes_its_resume(self):
        self.client.force_authenticate(user=self.user)
        self.client.post(self.url, {}, format='json')

        self.application.delete()

        self.assertEqual(Resume.objects.count(), 0)

    def test_application_returns_job_description(self):
        self.client.force_authenticate(user=self.user)

        response = self.client.get(f'/api/applications/{self.application.id}/')

        self.assertEqual(response.data['data']['jobDescription'], 'We need Django.')
        self.assertEqual(response.data['data']['jobUrl'], '')


class ApplicationListTests(APITestCase):
    """Status filter, ordering and status counts on GET /api/applications/"""

    url = '/api/applications/'

    def setUp(self):
        Application.objects.all().delete()
        User.objects.all().delete()
        self.user = User.objects.create_user(username='owner', email='owner@example.com', password='pass12345')
        other = User.objects.create_user(username='other', email='other@example.com', password='pass12345')
        make_application(other, status='Accepted')
        for i, (company, status_, applied) in enumerate([
            ('Acme', 'Applied', '2026-10-01'), ('Globex', 'Interview', '2026-10-05'), ('Initech', 'Accepted', '2026-10-03'),
            ('Hooli', 'Applied', '2026-10-09'), ('Umbrella', 'Rejected', '2026-10-02'), ('Zed', 'Applied', '2026-10-07'),
        ]):
            make_application(self.user, company=company, status=status_, applied_date=applied, salary=100 * (i + 1))
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)

    def test_counts_cover_all_pages_and_only_the_users_rows(self):
        data = self.client.get(self.url, {'page_size': 2}).data['data']

        self.assertEqual(data['status_counts'], {'All': 6, 'Applied': 3, 'Interview': 1, 'Accepted': 1, 'Rejected': 1})
        self.assertEqual(len(data['results']), 2)

    def test_status_filter_is_server_side_and_counts_ignore_it(self):
        data = self.client.get(self.url, {'status': 'Applied', 'page_size': 2}).data['data']

        self.assertEqual(data['pagination']['total'], 3)
        self.assertEqual({r['status'] for r in data['results']}, {'Applied'})
        self.assertEqual(data['status_counts']['All'], 6)

    def test_counts_follow_the_search(self):
        data = self.client.get(self.url, {'search': 'acme'}).data['data']

        self.assertEqual(data['status_counts'], {'All': 1, 'Applied': 1})

    def test_default_order_is_newest_applied_first(self):
        companies = [r['company'] for r in self.client.get(self.url, {'page_size': 3}).data['data']['results']]

        self.assertEqual(companies, ['Hooli', 'Zed', 'Globex'])

    def test_ordering_by_column_and_unknown_values_fall_back(self):
        by_company = [r['company'] for r in self.client.get(self.url, {'ordering': 'company', 'page_size': 2}).data['data']['results']]
        by_salary = [r['company'] for r in self.client.get(self.url, {'ordering': '-salary', 'page_size': 1}).data['data']['results']]
        unknown = self.client.get(self.url, {'ordering': 'password', 'page_size': 1})

        self.assertEqual(by_company, ['Acme', 'Globex'])
        self.assertEqual(by_salary, ['Zed'])
        self.assertEqual(unknown.status_code, status.HTTP_200_OK)
        self.assertEqual(unknown.data['data']['results'][0]['company'], 'Hooli')
