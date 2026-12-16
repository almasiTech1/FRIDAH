import pytest
from django.test import override_settings
from rest_framework.test import APIClient

USSD = '/api/v1/ussd/webhook/'
BODY = {'sessionId': 's1', 'phoneNumber': '+254700000003', 'text': ''}


@pytest.mark.django_db
class TestUssdWebhook:
    @override_settings(DEBUG=False, USSD_SHARED_SECRET='')
    def test_refuses_everyone_in_production_when_no_secret_is_configured(self, tenant):
        r = APIClient().post(USSD, BODY, format='json')
        assert r.status_code == 403
        assert b'balance' not in r.content.lower()

    @override_settings(DEBUG=False, USSD_SHARED_SECRET='s3cret-value')
    def test_needs_the_right_secret_in_the_callback_url(self, tenant):
        c = APIClient()
        assert c.post(USSD, BODY, format='json').status_code == 403
        assert c.post(USSD + '?secret=wrong', BODY, format='json').status_code == 403
        assert c.post(USSD + '?secret=', BODY, format='json').status_code == 403
        assert c.post(USSD + '?secret=s3cret-value', BODY, format='json').status_code == 200

    @override_settings(DEBUG=True, USSD_SHARED_SECRET='')
    def test_local_development_still_works_without_a_secret(self, tenant):
        assert APIClient().post(USSD, BODY, format='json').status_code == 200


def test_ai_search_has_its_own_tight_limit():
    from django.conf import settings
    assert settings.REST_FRAMEWORK['DEFAULT_THROTTLE_RATES']['ai'] == '30/hour'
    from apps.ai.views import PropertyAssistantSearchView
    assert PropertyAssistantSearchView.throttle_scope == 'ai'
