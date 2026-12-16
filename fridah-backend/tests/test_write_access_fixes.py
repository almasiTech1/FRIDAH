"""Found by the access-control sweep: people could change records that were not theirs, and a few requests crashed (500)."""
import uuid

import pytest

from apps.audit.models import AuditLog
from apps.audit.services import log_action
from apps.properties.models import SavedProperty
from apps.rentals.models import MaintenanceRequest
from apps.rentals.signing import LeaseSignature
from apps.users.models import User


def make_user(i, role):
    return User.objects.create_user(username=f'w{i}', email=f'w{i}@t.com', password='StrongPass123!', role=role, phone_number=f'+2547001100{i:02d}')


@pytest.fixture
def maint(db, tenant, unit):
    return MaintenanceRequest.objects.create(tenant=tenant, unit=unit, category='plumbing', title='Leak', description='drip')


@pytest.mark.django_db
class TestMaintenanceResolve:
    url = staticmethod(lambda m: f'/api/v1/maintenance/{m.id}/resolve/')

    @pytest.mark.parametrize('role', ['tenant', 'landlord', 'service_provider', 'hotel_owner'])
    def test_strangers_cannot_close_other_peoples_requests(self, api_client, maint, role):
        api_client.force_authenticate(user=make_user(1, role))
        assert api_client.post(self.url(maint), {'notes': 'done'}, format='json').status_code == 403
        maint.refresh_from_db()
        assert maint.status != MaintenanceRequest.Status.RESOLVED

    def test_the_landlord_of_the_property_can(self, api_client, maint, landlord):
        api_client.force_authenticate(user=landlord)
        assert api_client.post(self.url(maint), {'notes': 'fixed'}, format='json').status_code == 200
        maint.refresh_from_db()
        assert maint.status == MaintenanceRequest.Status.RESOLVED and maint.resolution_notes == 'fixed'

    def test_the_assigned_provider_can(self, api_client, maint):
        provider = make_user(2, 'service_provider')
        maint.assigned_provider = provider; maint.save()
        api_client.force_authenticate(user=provider)
        assert api_client.post(self.url(maint), {'notes': 'done'}, format='json').status_code == 200

    def test_an_unassigned_provider_cannot(self, api_client, maint):
        api_client.force_authenticate(user=make_user(3, 'service_provider'))
        assert api_client.post(self.url(maint), {}, format='json').status_code == 403


@pytest.mark.django_db
class TestLeaseChanges:
    @pytest.mark.parametrize('action', ['activate', 'terminate'])
    def test_an_unrelated_landlord_cannot(self, api_client, lease, action):
        before = lease.status
        api_client.force_authenticate(user=make_user(4, 'landlord'))
        assert api_client.post(f'/api/v1/leases/{lease.id}/{action}/', {}, format='json').status_code == 403
        lease.refresh_from_db()
        assert lease.status == before

    @pytest.mark.parametrize('action', ['activate', 'terminate'])
    def test_the_leases_own_landlord_can(self, api_client, lease, landlord, action):
        api_client.force_authenticate(user=landlord)
        assert api_client.post(f'/api/v1/leases/{lease.id}/{action}/', {}, format='json').status_code == 200

    def test_tenants_cannot_terminate_their_own_lease_this_way(self, api_client, lease, tenant):
        api_client.force_authenticate(user=tenant)
        assert api_client.post(f'/api/v1/leases/{lease.id}/terminate/', {}, format='json').status_code == 403


@pytest.mark.django_db
class TestNoMoreCrashes:
    def test_removing_a_saved_property_that_is_not_saved_is_a_404(self, api_client, tenant):
        api_client.force_authenticate(user=tenant)
        assert api_client.delete(f'/api/v1/saved-properties/{uuid.uuid4()}/').status_code == 404

    def test_you_cannot_remove_someone_elses_saved_property(self, api_client, tenant, property_):
        SavedProperty.objects.create(user=tenant, property=property_)
        api_client.force_authenticate(user=make_user(5, 'tenant'))
        assert api_client.delete(f'/api/v1/saved-properties/{property_.id}/').status_code == 404
        assert SavedProperty.objects.filter(user=tenant).count() == 1

    def test_signing_a_lease_with_no_signing_started_is_a_clean_404(self, api_client, lease, tenant):
        api_client.force_authenticate(user=tenant)
        assert api_client.post(f'/api/v1/leases/{lease.id}/signature/sign/', {}, format='json').status_code == 404

    def test_a_stranger_signing_is_refused_not_crashed(self, api_client, lease):
        LeaseSignature.objects.create(lease=lease)
        api_client.force_authenticate(user=make_user(6, 'hotel_owner'))
        assert api_client.post(f'/api/v1/leases/{lease.id}/signature/sign/', {}, format='json').status_code == 403


@pytest.mark.django_db
class TestEvidenceCannotBeForged:
    def test_the_recorded_signing_address_is_the_real_one_even_with_a_forged_header(self, api_client, lease, tenant):
        LeaseSignature.objects.create(lease=lease)
        api_client.force_authenticate(user=tenant)
        r = api_client.post(f'/api/v1/leases/{lease.id}/signature/sign/', {}, format='json',
                            HTTP_X_FORWARDED_FOR='6.6.6.6, 203.0.113.7', REMOTE_ADDR='10.0.0.9')
        assert r.status_code == 200, r.data
        assert LeaseSignature.objects.get(lease=lease).tenant_ip == '203.0.113.7'      # what OUR proxy saw, not what the caller typed

    def test_a_chain_of_addresses_no_longer_breaks_signing(self, api_client, lease, tenant):
        LeaseSignature.objects.create(lease=lease)
        api_client.force_authenticate(user=tenant)
        r = api_client.post(f'/api/v1/leases/{lease.id}/signature/sign/', {}, format='json',
                            HTTP_X_FORWARDED_FOR='198.51.100.1, 203.0.113.7', REMOTE_ADDR='10.0.0.9')
        assert r.status_code == 200

    def test_the_audit_log_records_the_trusted_address(self, rf, tenant):
        request = rf.get('/', HTTP_X_FORWARDED_FOR='6.6.6.6, 203.0.113.7', REMOTE_ADDR='10.0.0.9')
        log_action(actor=tenant, action='test.action', request=request)
        assert AuditLog.objects.latest('created_at').ip_address == '203.0.113.7'
