import logging
from datetime import date

from django.db.models import Q
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.permissions import IsAuthenticated

from ..mixins import ObjectManager, APIResponse
from ..models import Application, OnlineJob
from ..serializers import ApplicationSerializer
from ..utils import onlinejobs
from ..utils.pagination import CustomPageNumberPagination

logger = logging.getLogger(__name__)
NOT_ENABLED = 'OnlineJobs.ph jobs are not enabled for your account.'


def job_row(job, tracked):
    return {
        'id': job.id,
        'title': job.title,
        'company': job.company,
        'location': '',
        'jobType': job.job_type,
        'salary': job.salary_text,
        'snippet': job.snippet[:400],
        'skills': job.skills,
        'url': job.url,
        'postedAt': job.posted_at.isoformat(),
        'applicationId': tracked.get(job.url),
    }


class OnlineJobAPIView(ObjectManager):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        """GET /jobs/onlinejobs/ - saved OnlineJobs.ph jobs (search, job_type, page, page_size)"""
        if not onlinejobs.allowed(request.user):
            return APIResponse.error(message=NOT_ENABLED, status_code=status.HTTP_403_FORBIDDEN)

        jobs = OnlineJob.objects.all()
        search = request.GET.get('search', '').strip()
        if search:
            jobs = jobs.filter(Q(title__icontains=search) | Q(snippet__icontains=search) | Q(skills__icontains=search))
        job_type = request.GET.get('job_type')
        if job_type:
            jobs = jobs.filter(job_type=job_type)

        paginator = CustomPageNumberPagination()
        page = paginator.paginate_queryset(jobs, request)
        tracked = dict(Application.objects.filter(user=request.user, job_url__in=[j.url for j in page]).values_list('job_url', 'id'))
        return APIResponse.success(data={
            'results': [job_row(job, tracked) for job in page],
            'pagination': {
                'page': paginator.page.number,
                'page_size': paginator.page.paginator.per_page,
                'total': paginator.page.paginator.count,
                'total_pages': paginator.page.paginator.num_pages,
            },
        })


class OnlineJobTrackAPIView(ObjectManager):
    permission_classes = [IsAuthenticated]

    def post(self, request, job_id):
        """POST /jobs/onlinejobs/{id}/track/ - add the job to the user's applications with its full text"""
        if not onlinejobs.allowed(request.user):
            return APIResponse.error(message=NOT_ENABLED, status_code=status.HTTP_403_FORBIDDEN)

        job = get_object_or_404(OnlineJob, id=job_id)
        existing = Application.objects.filter(user=request.user, job_url=job.url).first()
        if existing:
            return APIResponse.success(data=ApplicationSerializer(existing).data, message='Already in your applications')

        try:
            description = onlinejobs.fetch_description(job.url)
        except Exception:  # the excerpt is still useful if the page cannot be read
            logger.warning('Could not read OnlineJobs.ph posting %s', job.url, exc_info=True)
            description = ''

        application = Application.objects.create(
            user=request.user,
            company=job.company or 'OnlineJobs.ph employer',
            position=job.title,
            applied_date=date.today(),
            job_type=onlinejobs.APPLICATION_TYPES.get(job.job_type, Application.JobType.FULL_TIME),
            job_description=description or job.snippet,
            job_url=job.url,
        )
        return APIResponse.success(data=ApplicationSerializer(application).data, status_code=status.HTTP_201_CREATED)
