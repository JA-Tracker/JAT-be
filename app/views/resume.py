from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from django.shortcuts import get_object_or_404

from ..models import Application, Resume
from ..serializers import ResumeSerializer, ResumeWriteSerializer
from ..mixins import ObjectManager, APIResponse
from ..mixins.audit import AuditMixin


class ResumeAPIView(ObjectManager, AuditMixin):
    """The user's base resume, the one every tailored copy starts from"""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        """GET /resume/ - The base resume, or no data if there is none yet"""
        resume = Resume.objects.filter(user=request.user, application__isnull=True).first()
        return APIResponse.success(data=ResumeSerializer(resume).data if resume else None)

    def put(self, request):
        """PUT /resume/ - Create or replace the base resume"""
        resume = Resume.objects.filter(user=request.user, application__isnull=True).first()
        serializer_result = self.validate_serializer(ResumeWriteSerializer, request.data, instance=resume)
        if not isinstance(serializer_result, ResumeWriteSerializer):
            return serializer_result
        resume = serializer_result.save(user=request.user)
        return APIResponse.success(data=ResumeSerializer(resume).data)


class ApplicationResumeAPIView(ObjectManager, AuditMixin):
    """The resume tailored to one application"""
    permission_classes = [IsAuthenticated]

    def get(self, request, application_id):
        """GET /applications/{id}/resume/ - The tailored resume, or no data if there is none yet"""
        application = get_object_or_404(Application, id=application_id, user=request.user)
        resume = Resume.objects.filter(application=application).first()
        return APIResponse.success(data=ResumeSerializer(resume).data if resume else None)

    def post(self, request, application_id):
        """POST /applications/{id}/resume/ - Start a tailored copy of the base resume (or of the given content)"""
        application = get_object_or_404(Application, id=application_id, user=request.user)
        if Resume.objects.filter(application=application).exists():
            return APIResponse.error(message="This application already has a resume")

        data = request.data if 'content' in request.data else {
            'content': Resume.objects.filter(user=request.user, application__isnull=True)
            .values_list('content', flat=True).first() or {}
        }
        serializer_result = self.validate_serializer(ResumeWriteSerializer, data)
        if not isinstance(serializer_result, ResumeWriteSerializer):
            return serializer_result
        resume = serializer_result.save(user=request.user, application=application)
        return APIResponse.success(data=ResumeSerializer(resume).data, status_code=status.HTTP_201_CREATED)

    def put(self, request, application_id):
        """PUT /applications/{id}/resume/ - Save the tailored resume"""
        resume = get_object_or_404(Resume, application_id=application_id, application__user=request.user)
        serializer_result = self.validate_serializer(ResumeWriteSerializer, request.data, instance=resume)
        if not isinstance(serializer_result, ResumeWriteSerializer):
            return serializer_result
        resume = serializer_result.save()
        return APIResponse.success(data=ResumeSerializer(resume).data)

    def delete(self, request, application_id):
        """DELETE /applications/{id}/resume/ - Discard the tailored resume"""
        resume = get_object_or_404(Resume, application_id=application_id, application__user=request.user)
        resume.delete()
        return APIResponse.success(message="Tailored resume deleted")
