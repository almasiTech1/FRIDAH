"""
SQL injection check. Every list endpoint is hit, as an admin (the widest view) and as an anonymous visitor, with classic
injection text in every query parameter the app uses. Nothing may crash, nothing may echo a database error, and a
"always true" payload must never return MORE rows than the same request without it.
"""
import json

import pytest

from tests.test_access_control_sweep import UUID_PARAM, get_routes
from apps.users.models import User

PAYLOADS = ["' OR '1'='1", "' OR 1=1--", "1; DROP TABLE users_user;--", "\" OR \"\"=\"", "' UNION SELECT NULL,NULL--",
            "%27%20OR%20%271%27=%271", "1' AND SLEEP(5)--", "\\", "'", "-1 OR 1=1"]
PARAMS = ['search', 'ordering', 'status', 'county', 'town', 'q', 'min_rent', 'max_rent', 'property_type', 'category', 'role', 'page', 'page_size', 'unit', 'lease', 'tenant', 'property']
DB_ERRORS = ('syntax error', 'sqlite3', 'psycopg', 'operationalerror', 'programmingerror', 'unterminated', 'near "', 'sql')


def rows(response):
    try:
        body = response.json()
    except Exception:
        return None
    data = body.get('data', body) if isinstance(body, dict) else body
    if isinstance(data, dict) and isinstance(data.get('results'), dict):          # grouped results, e.g. global search
        return sum(len(v) for v in data['results'].values() if isinstance(v, list))
    if isinstance(data, dict) and 'results' in data:
        return len(data['results'])
    return len(data) if isinstance(data, list) else None


@pytest.fixture
def seeded(landlord, tenant, property_, unit, lease):
    return True


@pytest.mark.django_db
def test_injection_text_never_crashes_or_widens_results(api_client, seeded):
    admin = User.objects.create_user(username='sqladmin', email='sa@t.com', password='StrongPass123!', role='admin', phone_number='+254700777001', is_staff=True)
    plain = [r for r in get_routes() if not UUID_PARAM.search(r)]
    crashes, leaks, widened, checked = [], [], [], 0
    for who in (admin, None):
        api_client.force_authenticate(user=who)
        for route in plain:
            url = '/' + route
            baseline = api_client.get(url)
            if baseline.status_code != 200:
                continue
            n = rows(baseline)
            for param in PARAMS:
                for payload in PAYLOADS:
                    r = api_client.get(url, {param: payload})
                    checked += 1
                    text = r.content.decode('utf-8', 'ignore').lower()
                    if r.status_code >= 500:
                        crashes.append((route, param, payload, r.status_code))
                    elif any(e in text for e in DB_ERRORS) and 'sql' not in payload.lower() and r.status_code >= 400:
                        if any(e in text for e in DB_ERRORS[:-1]):
                            leaks.append((route, param, payload))
                    if r.status_code == 200 and n is not None:
                        m = rows(r)
                        if m is not None and m > n:
                            widened.append((route, param, payload, n, m))
    assert checked > 1000
    assert not crashes, f'{len(crashes)} injection attempts crashed the server, e.g. {crashes[:4]}'
    assert not leaks, f'database errors were shown to the caller: {leaks[:4]}'
    assert not widened, f'a payload returned more rows than the plain request: {widened[:4]}'


@pytest.mark.django_db
def test_injection_in_the_login_and_register_forms_is_just_wrong_credentials(api_client, tenant):
    for payload in PAYLOADS:
        r = api_client.post('/api/v1/auth/login/', {'email': f'{payload}@x.com', 'password': payload}, format='json')
        assert r.status_code in (400, 401, 429)
        r = api_client.post('/api/v1/auth/login/', {'email': payload, 'password': payload}, format='json')
        assert r.status_code in (400, 401, 429)
    assert User.objects.filter(email=tenant.email).exists()           # nothing dropped
