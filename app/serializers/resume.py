import json

from rest_framework import serializers

from ..models import Resume

# A full two-page resume with its settings is ~20 KB; anything far larger is not a resume.
MAX_RESUME_CONTENT_BYTES = 200_000


class ResumeSerializer(serializers.ModelSerializer):
    """Resume Display Serializer with explicit output structure"""

    def to_representation(self, instance):
        response = {}
        response["id"] = instance.id
        response["applicationId"] = instance.application_id
        response["content"] = instance.content
        response["updatedAt"] = instance.updated_at.isoformat()

        return response


class ResumeWriteSerializer(serializers.ModelSerializer):
    """Resume Write Serializer: the editor's JSON, checked for shape and size only"""

    class Meta:
        model = Resume
        fields = ('content',)

    def validate_content(self, value):
        if not isinstance(value, dict):
            raise serializers.ValidationError("Content must be a JSON object.")
        if len(json.dumps(value)) > MAX_RESUME_CONTENT_BYTES:
            raise serializers.ValidationError("This resume is too large to save.")
        return value
