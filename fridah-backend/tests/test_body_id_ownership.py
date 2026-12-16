"""
IDs sent in the request BODY are as untrusted as IDs in the URL (found by probing every create endpoint):
people could open leases on other landlords' units, flag any tenant, review any job or stay, quote on finished jobs,
and book one listing at another listing's price. Each rule below has a "can" and a "cannot" side.
"""
from datetime import date, timedelta
from decimal import Decimal

import pytest

from apps.bookings.models import Booking
from apps.factories import ListingFactory, RoomTypeFactory
from apps.rentals.models import Lease, MaintenanceRequest
from apps.services.models import JobReview, Quote, ServiceCategory, ServiceJob
from apps.users.models import TenantBlacklistEntry, User


def make_user(i, role):
    return User.objects.create_user(username=f'b{i}', email=f'b{i}@t.com', password='StrongPass123!', role=role, phone_number=f'+2547004400{i:02d}')


@pytest.fixture
def outsider_landlord(db):
    return make_user(1, 'landlord')


@pytest.mark.django_db
class TestLeases:
    def body(self, unit, tenant):
        return {'unit': str(unit.id), 'tenant': str(tenant.id), 'start_date': '2026-01-01', 'end_date': '2027-01-01',
                'rent_amount': '25000', 'deposit_amount': '0', 'rent_due_day': 5}

    def test_another_landlord_cannot_open_a_lease_on_my_unit(self, api_client, unit, tenant, outsider_landlord):
        api_client.force_authenticate(user=outsider_landlord)
        before = Lease.objects.count()
        r = api_client.post('/api/v1/leases/', self.body(unit, tenant), format='json')
        assert r.status_code == 400 and Lease.objects.count() == before

    def test_the_owner_can(self, api_client, unit, landlord):
        newcomer = make_user(2, 'tenant')
        api_client.force_authenticate(user=landlord)
        r = api_client.post('/api/v1/leases/', self.body(unit, newcomer), format='json')
        assert r.status_code == 201, r.data

    def test_the_tenant_must_be_a_tenant(self, api_client, unit, landlord, outsider_landlord):
        api_client.force_authenticate(user=landlord)
        assert api_client.post('/api/v1/leases/', self.body(unit, outsider_landlord), format='json').status_code == 400


@pytest.mark.django_db
class TestBlacklist:
    def body(self, lease, tenant, **extra):
        return {'tenant': str(tenant.id), 'lease': str(lease.id), 'reason': 'non_payment', 'details': 'x', 'amount_owed': '1000', **extra}

    def test_another_landlord_cannot_flag_my_tenant(self, api_client, lease, tenant, outsider_landlord):
        api_client.force_authenticate(user=outsider_landlord)
        r = api_client.post('/api/v1/blacklist/flag/', self.body(lease, tenant), format='json')
        assert r.status_code == 400 and not TenantBlacklistEntry.objects.exists()

    def test_the_landlord_with_that_lease_can(self, api_client, lease, tenant, landlord):
        api_client.force_authenticate(user=landlord)
        assert api_client.post('/api/v1/blacklist/flag/', self.body(lease, tenant), format='json').status_code == 201

    def test_the_tenant_must_be_the_one_on_the_lease(self, api_client, lease, landlord):
        api_client.force_authenticate(user=landlord)
        stranger = make_user(3, 'tenant')
        assert api_client.post('/api/v1/blacklist/flag/', self.body(lease, stranger), format='json').status_code == 400

    def test_a_lease_is_required(self, api_client, tenant, landlord):
        api_client.force_authenticate(user=landlord)
        r = api_client.post('/api/v1/blacklist/flag/', {'tenant': str(tenant.id), 'reason': 'non_payment', 'details': 'x', 'amount_owed': '1'}, format='json')
        assert r.status_code == 400


@pytest.mark.django_db
class TestMaintenanceRequests:
    def body(self, unit, **extra):
        return {'unit': str(unit.id), 'category': 'plumbing', 'title': 'Leak', 'description': 'drip', **extra}

    def test_a_tenant_cannot_file_a_request_on_a_unit_they_do_not_rent(self, api_client, unit):
        api_client.force_authenticate(user=make_user(4, 'tenant'))
        assert api_client.post('/api/v1/maintenance/', self.body(unit), format='json').status_code == 400
        assert not MaintenanceRequest.objects.exists()

    def test_a_new_request_starts_open_and_unassigned_whatever_the_body_says(self, api_client, unit, tenant, lease):
        provider = make_user(5, 'service_provider')
        api_client.force_authenticate(user=tenant)
        r = api_client.post('/api/v1/maintenance/', self.body(unit, status='resolved', assigned_provider=str(provider.id), resolution_notes='all done'), format='json')
        assert r.status_code == 201, r.data
        req = MaintenanceRequest.objects.get()
        assert req.status != MaintenanceRequest.Status.RESOLVED and req.assigned_provider is None and req.resolution_notes == ''

    def test_a_tenant_cannot_close_or_assign_their_own_request_by_editing_it(self, api_client, unit, tenant, lease):
        req = MaintenanceRequest.objects.create(tenant=tenant, unit=unit, category='plumbing', title='t', description='d')
        provider = make_user(6, 'service_provider')
        api_client.force_authenticate(user=tenant)
        assert api_client.patch(f'/api/v1/maintenance/{req.id}/', {'status': 'resolved'}, format='json').status_code == 403
        assert api_client.patch(f'/api/v1/maintenance/{req.id}/', {'assigned_provider': str(provider.id)}, format='json').status_code == 403
        assert api_client.patch(f'/api/v1/maintenance/{req.id}/', {'title': 'Bigger leak'}, format='json').status_code == 200   # ordinary edits still work
        req.refresh_from_db()
        assert req.title == 'Bigger leak' and req.assigned_provider is None

    def test_the_assigned_provider_cannot_edit_the_request_and_uses_the_resolve_endpoint_instead(self, api_client, unit, tenant, lease):
        provider = make_user(7, 'service_provider')
        req = MaintenanceRequest.objects.create(tenant=tenant, unit=unit, category='plumbing', title='t', description='d', assigned_provider=provider)
        api_client.force_authenticate(user=provider)
        assert api_client.patch(f'/api/v1/maintenance/{req.id}/', {'assigned_provider': str(make_user(8, 'service_provider').id)}, format='json').status_code == 403
        assert api_client.post(f'/api/v1/maintenance/{req.id}/resolve/', {'notes': 'fixed'}, format='json').status_code == 200

    def test_the_landlord_can_manage_it(self, api_client, unit, tenant, lease, landlord):
        req = MaintenanceRequest.objects.create(tenant=tenant, unit=unit, category='plumbing', title='t', description='d')
        api_client.force_authenticate(user=landlord)
        assert api_client.patch(f'/api/v1/maintenance/{req.id}/', {'status': 'in_progress'}, format='json').status_code == 200


@pytest.mark.django_db
class TestServiceJobs:
    @pytest.fixture
    def category(self, db):
        return ServiceCategory.objects.create(name='Plumbing')

    def job_body(self, category, **extra):
        return {'category': str(category.id), 'title': 'Fix tap', 'description': 'x', 'county': 'Nairobi', 'town': 'Westlands', **extra}

    def test_you_cannot_attach_someone_elses_maintenance_request_to_a_job(self, api_client, unit, tenant, lease, category, outsider_landlord):
        req = MaintenanceRequest.objects.create(tenant=tenant, unit=unit, category='plumbing', title='t', description='d')
        api_client.force_authenticate(user=outsider_landlord)
        assert api_client.post('/api/v1/jobs/', self.job_body(category, maintenance_request=str(req.id)), format='json').status_code == 400

    def test_the_landlord_can_attach_their_own(self, api_client, unit, tenant, lease, category, landlord):
        req = MaintenanceRequest.objects.create(tenant=tenant, unit=unit, category='plumbing', title='t', description='d')
        api_client.force_authenticate(user=landlord)
        assert api_client.post('/api/v1/jobs/', self.job_body(category, maintenance_request=str(req.id)), format='json').status_code == 201

    def make_job(self, category, poster, status=ServiceJob.Status.OPEN):
        return ServiceJob.objects.create(posted_by=poster, category=category, title='J', description='d', county='N', town='T', status=status)

    def test_quotes_only_on_open_jobs_once_and_never_on_your_own(self, api_client, category, landlord):
        provider = make_user(9, 'service_provider')
        done = self.make_job(category, landlord, ServiceJob.Status.COMPLETED)
        assigned = self.make_job(category, landlord, ServiceJob.Status.ASSIGNED)
        open_job = self.make_job(category, landlord)
        api_client.force_authenticate(user=provider)
        q = lambda j: api_client.post('/api/v1/quotes/', {'job': str(j.id), 'amount': '1500', 'estimated_days': 1}, format='json')
        assert q(done).status_code == 400 and q(assigned).status_code == 400
        assigned.refresh_from_db(); done.refresh_from_db()
        assert assigned.status == ServiceJob.Status.ASSIGNED and done.status == ServiceJob.Status.COMPLETED      # no silent status reset
        assert q(open_job).status_code == 201
        open_job.refresh_from_db(); assert open_job.status == ServiceJob.Status.QUOTED
        assert q(open_job).status_code == 400                                                                    # no second quote
        api_client.force_authenticate(user=make_user(10, 'service_provider'))
        assert q(open_job).status_code == 201                                                                    # a different provider can

    def test_reviews_only_from_the_poster_of_a_finished_job(self, api_client, category, landlord):
        job = self.make_job(category, landlord, ServiceJob.Status.COMPLETED)
        pending = self.make_job(category, landlord, ServiceJob.Status.IN_PROGRESS)
        review = lambda j, rating=5: api_client.post('/api/v1/job-reviews/', {'job': str(j.id), 'rating': rating, 'comment': 'ok'}, format='json')
        api_client.force_authenticate(user=make_user(11, 'tenant'))
        assert review(job).status_code == 400 and not JobReview.objects.exists()           # a stranger
        api_client.force_authenticate(user=landlord)
        assert review(pending).status_code == 400                                          # not finished
        assert review(job, rating=9).status_code == 400                                    # out of range
        assert review(job).status_code == 201
        assert review(job).status_code == 400                                              # once only


@pytest.mark.django_db
class TestBookings:
    def body(self, listing, room, **extra):
        today = date.today()
        return {'listing': str(listing.id), 'room_type': str(room.id), 'check_in_date': str(today + timedelta(days=10)),
                'check_out_date': str(today + timedelta(days=12)), 'num_guests': 2, 'num_rooms': 1, **extra}

    def test_a_valid_booking_is_priced_from_its_own_room(self, api_client, tenant):
        listing = ListingFactory(); room = RoomTypeFactory(listing=listing, price_per_night=4000)
        api_client.force_authenticate(user=tenant)
        r = api_client.post('/api/v1/bookings/', self.body(listing, room), format='json')
        assert r.status_code == 201, r.data
        assert Booking.objects.get().total_amount == Decimal('8000')

    def test_a_cheap_room_from_another_listing_cannot_be_used_to_book_this_one(self, api_client, tenant):
        pricey, cheap_listing = ListingFactory(), ListingFactory()
        cheap = RoomTypeFactory(listing=cheap_listing, price_per_night=100)
        api_client.force_authenticate(user=tenant)
        assert api_client.post('/api/v1/bookings/', self.body(pricey, cheap), format='json').status_code == 400
        assert not Booking.objects.exists()

    def test_listings_that_are_not_active_cannot_be_booked(self, api_client, tenant):
        listing = ListingFactory(status='pending_approval'); room = RoomTypeFactory(listing=listing)
        api_client.force_authenticate(user=tenant)
        assert api_client.post('/api/v1/bookings/', self.body(listing, room), format='json').status_code == 400

    def test_past_dates_are_refused(self, api_client, tenant):
        listing = ListingFactory(); room = RoomTypeFactory(listing=listing)
        api_client.force_authenticate(user=tenant)
        yesterday = date.today() - timedelta(days=3)
        r = api_client.post('/api/v1/bookings/', self.body(listing, room, check_in_date=str(yesterday), check_out_date=str(yesterday + timedelta(days=1))), format='json')
        assert r.status_code == 400

    def test_reviews_only_by_the_guest_after_checkout(self, api_client, tenant):
        listing = ListingFactory(); room = RoomTypeFactory(listing=listing)
        mk = lambda status: Booking.objects.create(guest=tenant, host=listing.host, listing=listing, room_type=room, check_in_date=date(2026, 1, 1),
                                                    check_out_date=date(2026, 1, 3), num_guests=1, total_amount=Decimal('100'), status=status)
        stay, ongoing = mk(Booking.Status.CHECKED_OUT), mk(Booking.Status.CHECKED_IN)
        post = lambda b, rating=5: api_client.post('/api/v1/bookings/reviews/', {'booking': str(b.id), 'rating': rating, 'comment': 'nice'}, format='json')
        api_client.force_authenticate(user=make_user(12, 'tenant'))
        assert post(stay).status_code == 400                                                # not their stay
        api_client.force_authenticate(user=tenant)
        assert post(ongoing).status_code == 400                                             # not checked out yet
        assert post(stay, rating=0).status_code == 400
        assert post(stay).status_code == 201
