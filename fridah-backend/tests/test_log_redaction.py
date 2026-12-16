import logging

import pytest
from django.test import Client, RequestFactory

from apps.users.middleware import safe_path


def test_secrets_in_the_query_string_are_blanked_but_other_parts_are_kept():
    rf = RequestFactory()
    assert safe_path(rf.get('/api/v1/ussd/webhook/?secret=s3cret&x=1')) == '/api/v1/ussd/webhook/?secret=***&x=1'
    assert safe_path(rf.get('/api/v1/files/private/?t=abc.def.ghi')) == '/api/v1/files/private/?t=***'
    assert safe_path(rf.get('/api/v1/properties/?county=Nairobi&page=2')) == '/api/v1/properties/?county=Nairobi&page=2'
    assert safe_path(rf.get('/api/v1/x/')) == '/api/v1/x/'
    assert safe_path(rf.get('/a/?TOKEN=zzz&code=123456')) == '/a/?TOKEN=***&code=***'


@pytest.mark.django_db
def test_the_real_log_line_never_contains_the_secret(caplog):
    with caplog.at_level(logging.INFO, logger='django'):
        Client().post('/api/v1/ussd/webhook/?secret=TOP-SECRET-VALUE', {})
    assert any('/api/v1/ussd/webhook/' in r.getMessage() for r in caplog.records)
    assert not any('TOP-SECRET-VALUE' in r.getMessage() for r in caplog.records)
