import json
import re

from rest_framework.permissions import IsAuthenticated

from ..mixins import ObjectManager, APIResponse
from ..mixins.audit import AuditMixin
from ..utils.ai_prompts import IMPORT_INSTRUCTION, TAILOR_INSTRUCTION
from ..utils.gemini import (
    AiError, GEMINI_MODEL, GEMINI_TAILOR_MODEL, MAX_POSTING_CHARS, MAX_RESUME_CHARS, MIN_POSTING_CHARS,
    RESUME_CONTENT_SCHEMA, TAILOR_ANALYSIS_SCHEMA, TAILOR_PAYLOAD_SCHEMA,
    check_rate_limit, generate_json, schema_problem,
)

# Text that could close our own tags early and smuggle instructions outside them.
OWN_TAGS = re.compile(r'<\/?\s*(job_posting|resume)\s*>', re.IGNORECASE)


class AiImportAPIView(ObjectManager, AuditMixin):
    """POST /ai/import/ - Resume text (contact details already swapped for placeholders) to resume JSON"""
    permission_classes = [IsAuthenticated]

    def post(self, request):
        text = request.data.get('text')
        if not isinstance(text, str) or not text.strip() or len(text) > MAX_RESUME_CHARS:
            return APIResponse.error(message=f"Send between 1 and {MAX_RESUME_CHARS:,} characters of resume text.")
        try:
            check_rate_limit(request.user)
            content = generate_json(
                GEMINI_MODEL, IMPORT_INSTRUCTION, f'<resume>\n{text}\n</resume>', RESUME_CONTENT_SCHEMA, timeout=60
            )
        except AiError as exc:
            return APIResponse.error(message=str(exc), status_code=exc.status)
        if not isinstance(content, dict):
            return APIResponse.error(message="Gemini's answer did not match the resume format. Try again.", status_code=502)
        # Untrusted: the browser validates it with the resume schema before using it.
        return APIResponse.success(data={'content': content, 'model': GEMINI_MODEL})


class AiTailorAPIView(ObjectManager, AuditMixin):
    """POST /ai/tailor/ - A job posting's keywords and suggested rewrites of the resume (which has no contact details)"""
    permission_classes = [IsAuthenticated]

    def post(self, request):
        posting = request.data.get('posting')
        resume = request.data.get('resume')
        # Strict: a field that should never leave the browser (name, email, phone...) is rejected, not ignored.
        if (
            not isinstance(posting, str)
            or not MIN_POSTING_CHARS <= len(posting) <= MAX_POSTING_CHARS
            or schema_problem(resume, TAILOR_PAYLOAD_SCHEMA)
        ):
            return APIResponse.error(
                message=f"Send a job posting of {MIN_POSTING_CHARS} to {MAX_POSTING_CHARS:,} characters, "
                        "and your resume without contact details."
            )

        neutral_posting = OWN_TAGS.sub(r'[\1]', posting)
        neutral_resume = OWN_TAGS.sub(r'[\1]', json.dumps(resume, ensure_ascii=False, separators=(',', ':')))
        contents = f'<job_posting>\n{neutral_posting}\n</job_posting>\n\n<resume>\n{neutral_resume}\n</resume>'
        try:
            check_rate_limit(request.user)
            model = GEMINI_TAILOR_MODEL
            try:
                analysis = generate_json(model, TAILOR_INSTRUCTION, contents, TAILOR_ANALYSIS_SCHEMA, timeout=90)
            except AiError as exc:
                # The stronger model is busy, out of quota or not available to this key: use the lighter one.
                if model == GEMINI_MODEL or not exc.fall_back:
                    raise
                model = GEMINI_MODEL
                analysis = generate_json(model, TAILOR_INSTRUCTION, contents, TAILOR_ANALYSIS_SCHEMA, timeout=90)
        except AiError as exc:
            return APIResponse.error(message=str(exc), status_code=exc.status)
        if not isinstance(analysis, dict):
            return APIResponse.error(message="Gemini's answer did not match the expected format. Try again.", status_code=502)
        # Untrusted: the browser drops bad items and checks every suggestion against the resume.
        return APIResponse.success(data={'analysis': analysis, 'model': model})
