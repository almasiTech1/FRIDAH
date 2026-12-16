from rest_framework.views import exception_handler
from rest_framework.response import Response
from rest_framework import status
import logging

from django.core.exceptions import ValidationError as DjangoValidationError

logger = logging.getLogger('django')


def custom_exception_handler(exc, context):
    # A malformed value in a URL filter (for example ?property=abc where an ID is expected) makes Django's database
    # layer raise its own ValidationError, which DRF does not know and would report as a server crash (500).
    # It is the caller's mistake, so answer 400 and never run the request further.
    if isinstance(exc, DjangoValidationError):
        return Response(
            {'success': False, 'error': {'code': 400, 'message': 'One of the values you sent is not valid.',
                                         'details': list(getattr(exc, 'messages', []))[:3]}},
            status=status.HTTP_400_BAD_REQUEST,
        )
    response = exception_handler(exc, context)

    if response is not None:
        error_data = {
            'success': False,
            'error': {
                'code': response.status_code,
                'message': _extract_message(response.data),
                'details': response.data,
            }
        }
        response.data = error_data
        return response

    logger.error("Unhandled exception: %s", exc, exc_info=True)
    return Response(
        {
            'success': False,
            'error': {
                'code': 500,
                'message': 'An unexpected error occurred. Please try again.',
                'details': str(exc) if context.get('request') and getattr(context['request'], 'user', None) and context['request'].user.is_staff else None,
            }
        },
        status=status.HTTP_500_INTERNAL_SERVER_ERROR
    )


def _extract_message(data):
    if isinstance(data, dict):
        if 'detail' in data:
            return str(data['detail'])
        for key, value in data.items():
            if isinstance(value, list) and value:
                return f"{key}: {value[0]}"
            return f"{key}: {value}"
    if isinstance(data, list) and data:
        return str(data[0])
    return "Request failed"
