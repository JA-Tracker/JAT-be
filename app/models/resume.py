from django.db import models
from django.db.models import Q

from .user import User
from .application import Application


class Resume(models.Model):
    """
    A resume as the editor stores it: {"resume", "settings", "job"} JSON, validated in the browser.
    Without an application it is the user's base resume; with one it is a copy tailored to that job.
    """
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='resumes')
    application = models.OneToOneField(
        Application, on_delete=models.CASCADE, null=True, blank=True, related_name='resume'
    )
    content = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        if self.application_id:
            return f"Resume for {self.application}"
        return f"{self.user.email}'s base resume"

    class Meta:
        db_table = 'resume'
        constraints = [
            models.UniqueConstraint(
                fields=['user'], condition=Q(application__isnull=True), name='one_base_resume_per_user'
            ),
        ]
