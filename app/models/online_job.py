from django.db import models


class OnlineJob(models.Model):
    """A job from OnlineJobs.ph's public search, kept for the owner's personal job board."""

    external_id = models.CharField(max_length=20, unique=True)
    title = models.CharField(max_length=300)
    # OnlineJobs.ph hides the employer name from visitors who are not logged in
    company = models.CharField(max_length=200, blank=True, default='')
    job_type = models.CharField(max_length=20, blank=True, default='')
    salary_text = models.CharField(max_length=100, blank=True, default='')
    snippet = models.TextField(blank=True, default='')
    skills = models.JSONField(default=list, blank=True)
    url = models.URLField(max_length=500)
    posted_at = models.DateTimeField()
    fetched_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.title

    class Meta:
        db_table = 'online_job'
        ordering = ['-posted_at', '-id']
