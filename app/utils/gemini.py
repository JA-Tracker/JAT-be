"""
Server-side Gemini access for the resume editor: one JSON-only call, errors the user can act on,
a per-user rate limit and a check of the tailoring request against its JSON Schema.

The schemas in ai_schemas/ are generated from the frontend's zod types (src/types/resume.ts and
src/types/tailor.ts) by JAT-fe/scripts/export-ai-schemas.mts. The browser validates every answer
again with zod, so a stale schema here fails safely: a mismatched answer is rejected, never applied.
"""
import json
import logging
import os
import time
import urllib.error
import urllib.request
from pathlib import Path

from django.core.cache import cache

logger = logging.getLogger(__name__)

API_URL = 'https://generativelanguage.googleapis.com/v1beta/models'
GEMINI_MODEL = os.getenv('GEMINI_MODEL') or 'gemini-3.5-flash-lite'
# Tailoring follows stricter rules, so it defaults to a stronger model and falls back to GEMINI_MODEL.
GEMINI_TAILOR_MODEL = os.getenv('GEMINI_TAILOR_MODEL') or 'gemini-3.8-flash'

MAX_RESUME_CHARS = 30_000
MIN_POSTING_CHARS = 200
MAX_POSTING_CHARS = 12_000

# Shared by every AI endpoint: (requests, seconds).
RATE_LIMITS = [(5, 60), (40, 24 * 60 * 60)]

_SCHEMA_DIR = Path(__file__).resolve().parent / 'ai_schemas'


def load_schema(name):
    with open(_SCHEMA_DIR / f'{name}.json', encoding='utf-8') as f:
        return json.load(f)


RESUME_CONTENT_SCHEMA = load_schema('resume_content')
TAILOR_ANALYSIS_SCHEMA = load_schema('tailor_analysis')
TAILOR_PAYLOAD_SCHEMA = load_schema('tailor_payload')


class AiError(Exception):
    """A failure the user can act on, with the HTTP status to send back."""

    def __init__(self, message, status, fall_back=False):
        super().__init__(message)
        self.status = status
        # True when the lighter model may still work: model missing, quota, or overloaded.
        self.fall_back = fall_back


def _explain(code, model):
    if code == 429:
        return AiError(
            "Gemini's free quota is used up for now. Try again later, or use File → Import → Copy AI prompt with any AI chat.",
            429, fall_back=True,
        )
    if code in (401, 403):
        return AiError("The Gemini API key was rejected. Check GEMINI_API_KEY in the backend .env.", 502)
    if code == 404:
        return AiError(f'The model "{model}" is not available to this key. Set GEMINI_MODEL in the backend .env.', 502, fall_back=True)
    if code >= 500:
        return AiError("Gemini is having trouble right now. Try again in a minute.", 502, fall_back=True)
    return AiError("Something went wrong talking to Gemini. Try again, or use Copy AI prompt instead.", 502)


def generate_json(model, instruction, contents, schema, timeout):
    """Ask Gemini for JSON matching `schema`. Returns the parsed answer (still untrusted) or raises AiError."""
    api_key = os.getenv('GEMINI_API_KEY')
    if not api_key:
        raise AiError("AI features are not set up: GEMINI_API_KEY is missing from the backend .env.", 503)

    body = json.dumps({
        'systemInstruction': {'parts': [{'text': instruction}]},
        'contents': [{'role': 'user', 'parts': [{'text': contents}]}],
        'generationConfig': {
            'responseMimeType': 'application/json',
            'responseJsonSchema': schema,
            'temperature': 0.2,
        },
    }).encode('utf-8')
    request = urllib.request.Request(
        f'{API_URL}/{model}:generateContent',
        data=body,
        method='POST',
        headers={'Content-Type': 'application/json', 'x-goog-api-key': api_key},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            answer = json.load(response)
    except urllib.error.HTTPError as exc:
        logger.warning('Gemini %s returned HTTP %s', model, exc.code)
        raise _explain(exc.code, model)
    except TimeoutError:
        raise AiError("Gemini took too long to answer. Try again in a moment.", 504)
    except urllib.error.URLError as exc:
        if isinstance(exc.reason, TimeoutError):
            raise AiError("Gemini took too long to answer. Try again in a moment.", 504)
        logger.warning('Could not reach Gemini: %s', exc.reason)
        raise AiError("Could not reach Gemini. Try again in a minute.", 502)

    candidates = answer.get('candidates') or [{}]
    parts = (candidates[0].get('content') or {}).get('parts') or []
    text = ''.join(part.get('text', '') for part in parts if not part.get('thought'))
    try:
        return json.loads(text)
    except ValueError:
        raise AiError("Gemini's answer was cut off or malformed. Try again.", 502)


def check_rate_limit(user, now=None):
    """Record one AI request for the user, or raise AiError(429) if they are over a limit.
    shortcut: the default cache is per process, fine for one Render instance; use Redis before scaling out."""
    now = time.time() if now is None else now
    key = f'ai-rate:{user.pk}'
    longest = max(seconds for _, seconds in RATE_LIMITS)
    recent = [t for t in cache.get(key, []) if now - t < longest]
    for limit, seconds in RATE_LIMITS:
        in_window = [t for t in recent if now - t < seconds]
        if len(in_window) >= limit:
            wait = int(in_window[0] + seconds - now) + 1
            when = f'{wait} seconds' if wait < 120 else f'{-(-wait // 60)} minutes'
            raise AiError(f'Too many AI requests. Try again in {when}.', 429)
    cache.set(key, recent + [now], longest)


def schema_problem(value, schema, path='resume'):
    """
    Check `value` against the subset of JSON Schema the generated tailor schema uses (type, properties,
    required, additionalProperties: false, items, maxItems, maxLength). Returns the first problem or None.
    """
    kind = schema.get('type')
    if kind == 'object':
        if not isinstance(value, dict):
            return f'{path} must be an object'
        properties = schema.get('properties', {})
        if schema.get('additionalProperties') is False:
            extra = sorted(set(value) - set(properties))
            if extra:
                return f'{path}.{extra[0]} is not allowed'
        for key in schema.get('required', []):
            if key not in value:
                return f'{path}.{key} is missing'
        for key, sub_schema in properties.items():
            if key in value:
                problem = schema_problem(value[key], sub_schema, f'{path}.{key}')
                if problem:
                    return problem
    elif kind == 'array':
        if not isinstance(value, list):
            return f'{path} must be a list'
        if 'maxItems' in schema and len(value) > schema['maxItems']:
            return f'{path} has more than {schema["maxItems"]} items'
        for index, item in enumerate(value):
            problem = schema_problem(item, schema.get('items', {}), f'{path}[{index}]')
            if problem:
                return problem
    elif kind == 'string':
        if not isinstance(value, str):
            return f'{path} must be text'
        if 'maxLength' in schema and len(value) > schema['maxLength']:
            return f'{path} is longer than {schema["maxLength"]} characters'
    elif kind == 'boolean':
        if not isinstance(value, bool):
            return f'{path} must be true or false'
    return None
