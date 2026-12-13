from rest_framework import status
from rest_framework.test import APIClient, APITestCase

from app.models import Application, User


class ApplicationImportAPITests(APITestCase):
    """Tests for POST /api/applications/import/"""

    url = '/api/applications/import/'

    def setUp(self):
        Application.objects.all().delete()
        User.objects.all().delete()
        self.user = User.objects.create_user(username='importer', email='importer@example.com', password='pass12345')
        self.other = User.objects.create_user(username='other', email='other@example.com', password='pass12345')
        self.client = APIClient()

    @staticmethod
    def row(**overrides):
        data = {'company': 'Acme', 'position': 'Engineer', 'applied_date': '2026-10-01'}
        data.update(overrides)
        return data

    def test_import_creates_all_rows_for_the_user(self):
        self.client.force_authenticate(user=self.user)
        payload = {'applications': [
            self.row(),
            self.row(company='Globex', status='Interview', interview_date='2026-10-20', salary=50000, job_type='Contract'),
        ]}

        response = self.client.post(self.url, payload, format='json')

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data['data']['created'], 2)
        self.assertEqual(Application.objects.filter(user=self.user).count(), 2)
        self.assertEqual(Application.objects.filter(user=self.other).count(), 0)
        self.assertEqual(Application.objects.get(company='Acme').status, 'Applied')

    def test_invalid_row_rejects_the_whole_import(self):
        self.client.force_authenticate(user=self.user)
        payload = {'applications': [self.row(), self.row(status='Maybe'), self.row(applied_date='not-a-date')]}

        response = self.client.post(self.url, payload, format='json')

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        bad_rows = [d['row'] for d in response.data['details']]
        self.assertEqual(bad_rows, [1, 2])
        self.assertEqual(Application.objects.count(), 0)

    def test_empty_or_missing_list_is_rejected(self):
        self.client.force_authenticate(user=self.user)
        for payload in ({}, {'applications': []}, {'applications': 'x'}):
            response = self.client.post(self.url, payload, format='json')
            self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_too_many_rows_is_rejected(self):
        self.client.force_authenticate(user=self.user)
        payload = {'applications': [self.row() for _ in range(501)]}

        response = self.client.post(self.url, payload, format='json')

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(Application.objects.count(), 0)

    def test_unauthenticated_request_is_rejected(self):
        response = self.client.post(self.url, {'applications': [self.row()]}, format='json')

        self.assertIn(response.status_code, (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN))
        self.assertEqual(Application.objects.count(), 0)
