import logging
import time
from urllib.parse import parse_qsl, urlencode

logger = logging.getLogger('django')

# Query values that act as passwords or access links (webhook secrets, signed file links, one-time codes...).
SENSITIVE_QUERY_KEYS = {'secret', 't', 'token', 'key', 'code', 'otp', 'password', 'hub.verify_token', 'api_key', 'access_token'}


def safe_path(request):
    """The request path for logs, with secret query values blanked so they never reach the log files."""
    query = request.META.get('QUERY_STRING', '')
    if not query:
        return request.path
    cleaned = [(k, '***' if k.lower() in SENSITIVE_QUERY_KEYS else v) for k, v in parse_qsl(query, keep_blank_values=True)]
    return f'{request.path}?{urlencode(cleaned, safe="*")}'


class RequestLoggingMiddleware:
    """Logs each request method/path/status/duration. Lightweight, production-safe."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        start = time.time()
        response = self.get_response(request)
        duration_ms = (time.time() - start) * 1000
        if request.path.startswith('/api/'):
            logger.info(
                "%s %s -> %s (%.1fms)",
                request.method, safe_path(request), response.status_code, duration_ms
            )
        return response
