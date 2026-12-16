"""
Broken access control sweep (OWASP A01).

One tenant (A) and their landlord own private records. Then every endpoint that takes a UUID is opened, with each of
A's record ids, by people who must NOT see or change them: an unrelated tenant, landlord, service provider and hotel
owner. Any 200 whose body contains the private id is a leak; any 2xx on a write is a hole; any 500 is a crash.
List endpoints are checked the same way: nothing of A's may appear in another person's list.
"""
import re
from datetime import date
from decimal import Decimal

import pytest
from django.urls import get_resolver

from apps.notifications.models import Notification
from apps.payments.models import Payment, WalletTransaction
from apps.rentals.models import Invoice, MaintenanceRequest
from apps.users.models import User

UUID_PARAM = re.compile(r'<(?:uuid:)?(\w+)>')
SKIP = ('files/private', 'auth/', 'mpesa/', 'webhook', 'schema', 'docs', 'verify')          # token-gated, public webhooks, auth


def walk(patterns, prefix=''):
    for p in patterns:
        if hasattr(p, 'url_patterns'):
            yield from walk(p.url_patterns, prefix + str(p.pattern))
        else:
            yield prefix + str(p.pattern), p.callback


def get_routes():
    out = []
    for route, cb in walk(get_resolver().url_patterns):
        cls = getattr(cb, 'cls', None) or getattr(cb, 'view_class', None)
        actions = getattr(cb, 'actions', None)
        allows_get = (actions and 'get' in actions) or (cls is not None and hasattr(cls, 'get'))
        route = route.replace('^', '').replace('$', '')
        if allows_get and route.startswith('api/v1/') and not any(s in route for s in SKIP) and '(?P' not in route:
            out.append(route)
    return sorted(set(out))


def write_routes():
    out = []
    for route, cb in walk(get_resolver().url_patterns):
        cls = getattr(cb, 'cls', None) or getattr(cb, 'view_class', None)
        actions = getattr(cb, 'actions', None)
        methods = set(actions) if actions else {m for m in ('post', 'put', 'patch', 'delete') if cls is not None and hasattr(cls, m)}
        methods &= {'post', 'put', 'patch', 'delete'}
        route = route.replace('^', '').replace('$', '')
        if methods and route.startswith('api/v1/') and not any(s in route for s in SKIP) and '(?P' not in route and len(UUID_PARAM.findall(route)) == 1:
            out.append((route, sorted(methods)))
    return out


@pytest.fixture
def world(db, landlord, tenant, property_, unit, lease):
    inv = Invoice.objects.create(lease=lease, tenant=tenant, invoice_type='rent', amount=Decimal('12345'),
                                 period_start=date(2026, 1, 1), period_end=date(2026, 1, 31), due_date=date(2026, 1, 5))
    pay = Payment.objects.create(payer=tenant, invoice=inv, amount=Decimal('777'), status=Payment.Status.COMPLETED)
    maint = MaintenanceRequest.objects.create(tenant=tenant, unit=unit, category='plumbing', title='Secret leak', description='private text')
    note = Notification.objects.create(user=tenant, title='Private note', message='for tenant only')
    wal = WalletTransaction.objects.create(user=landlord, entry_type='credit', amount=Decimal('999'), balance_after=Decimal('999'))
    ids = {str(o.pk) for o in (inv, pay, maint, note, wal, lease, unit, property_, tenant, landlord)}
    return {'ids': ids, 'invoice': inv}


@pytest.fixture
def outsiders(db):
    mk = lambda i, role: User.objects.create_user(username=f'out{i}', email=f'out{i}@t.com', password='StrongPass123!', role=role, phone_number=f'+2547000009{i:02d}')
    return {'tenant': mk(1, 'tenant'), 'landlord': mk(2, 'landlord'), 'provider': mk(3, 'service_provider'), 'hotel': mk(4, 'hotel_owner')}


def leaked(response, private_ids):
    text = response.content.decode('utf-8', 'ignore')
    return sorted(i for i in private_ids if i in text)


@pytest.mark.django_db
def test_nobody_can_read_someone_elses_records_by_id(api_client, world, outsiders):
    templated = [r for r in get_routes() if UUID_PARAM.search(r)]
    problems, crashes, checked = [], [], 0
    for role, user in outsiders.items():
        api_client.force_authenticate(user=user)
        for route in templated:
            if len(UUID_PARAM.findall(route)) != 1:
                continue
            for pid in world['ids']:
                url = '/' + UUID_PARAM.sub(pid, route)
                r = api_client.get(url)
                checked += 1
                if r.status_code >= 500:
                    crashes.append((role, url, r.status_code))
                elif r.status_code == 200 and pid in r.content.decode('utf-8', 'ignore'):
                    problems.append((role, url))
    assert checked > 500
    assert not problems, f'{len(problems)} records readable by the wrong person, e.g. {problems[:6]}'
    assert not crashes, f'{len(crashes)} requests crashed the server (500), e.g. {crashes[:6]}'


@pytest.mark.django_db
def test_lists_never_contain_other_peoples_records(api_client, world, outsiders):
    plain = [r for r in get_routes() if not UUID_PARAM.search(r)]
    problems, crashes = [], []
    for role, user in outsiders.items():
        api_client.force_authenticate(user=user)
        for route in plain:
            r = api_client.get('/' + route)
            if r.status_code >= 500:
                crashes.append((role, route, r.status_code))
            elif r.status_code == 200:
                found = leaked(r, world['ids'] - {str(user.pk)})
                if found:
                    problems.append((role, route, found[:2]))
    assert not problems, f"{len(problems)} list endpoints leak other people's records: {problems[:6]}"
    assert not crashes, f'{len(crashes)} list endpoints crashed (500): {crashes[:8]}'


@pytest.mark.django_db
def test_nobody_can_change_or_delete_someone_elses_records(api_client, world, outsiders):
    hits, crashes = set(), set()
    for role, user in outsiders.items():
        api_client.force_authenticate(user=user)
        for route, methods in write_routes():
            for pid in world['ids']:
                url = '/' + UUID_PARAM.sub(pid, route)
                for m in methods:
                    body = {'title': 'hacked', 'status': 'completed', 'amount': '1'} if m in ('patch', 'put') else {}
                    r = getattr(api_client, m)(url, body, format='json')
                    if r.status_code >= 500:
                        crashes.add((role, m.upper(), route))
                    elif 200 <= r.status_code < 300:
                        hits.add((role, m.upper(), route))
    assert not hits, f'{len(hits)} endpoints let the wrong person change a record: {sorted(hits)[:8]}'
    assert not crashes, f'{len(crashes)} endpoints crash (500) on bad input: {sorted(crashes)[:8]}'


@pytest.mark.django_db
class TestRiskScoreAccess:
    def url(self, tenant):
        return f'/api/v1/analytics/risk-score/{tenant.id}/'

    def test_a_landlord_sees_the_score_of_their_own_tenant(self, api_client, landlord, tenant, lease):
        api_client.force_authenticate(user=landlord)
        assert api_client.get(self.url(tenant)).status_code == 200

    def test_a_landlord_sees_the_score_of_someone_who_applied_to_them(self, api_client, landlord, db, property_, unit):
        from apps.rentals.models import RentalApplication
        applicant = User.objects.create_user(username='appl', email='appl@t.com', password='StrongPass123!', role='tenant', phone_number='+254700555001')
        RentalApplication.objects.create(unit=unit, tenant=applicant, status='pending')
        api_client.force_authenticate(user=landlord)
        assert api_client.get(self.url(applicant)).status_code == 200

    def test_an_unrelated_landlord_gets_a_plain_404_for_both_reading_and_recalculating(self, api_client, tenant, lease, outsiders):
        api_client.force_authenticate(user=outsiders['landlord'])
        assert api_client.get(self.url(tenant)).status_code == 404
        assert api_client.post(self.url(tenant)).status_code == 404

    def test_an_admin_can_always_see_it(self, api_client, tenant):
        admin = User.objects.create_user(username='realadmin', email='ra@t.com', password='StrongPass123!', role='admin', phone_number='+254700555777')
        api_client.force_authenticate(user=admin)
        assert api_client.get(self.url(tenant)).status_code == 200
