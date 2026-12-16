"""Paybill payments find their invoice even when the tenant typed the reference loosely or not at all, but only when safe."""
import hashlib
from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.test import override_settings
from django.utils import timezone

from apps.notifications.models import Notification
from apps.payments.models import PaybillTransaction
from apps.payments.services import manually_reconcile_paybill_transaction, reconcile_paybill_transaction
from apps.payments.tasks import send_payment_reminders
from apps.rentals.models import Invoice

N = {'n': 0}


def invoice_for(lease, tenant, amount='20000', due=None):
    return Invoice.objects.create(lease=lease, tenant=tenant, invoice_type='rent', amount=Decimal(amount),
                                  period_start=date(2026, 1, 1), period_end=date(2026, 1, 31), due_date=due or date(2026, 1, 5))


def paybill(amount='20000', ref='', msisdn='254700000003'):
    N['n'] += 1
    return PaybillTransaction.objects.create(mpesa_receipt_number=f'RCPT{N["n"]:05d}', amount=Decimal(amount), bill_ref_number=ref, msisdn=msisdn)


@pytest.mark.django_db
class TestReferenceMatching:
    @pytest.mark.parametrize('typed', ['{n}', '{n_lower}', '{n_nodash}', ' {n_spaced} ', '{n_nodash_lower}'])
    def test_loosely_typed_references_still_match(self, lease, tenant, typed):
        inv = invoice_for(lease, tenant)
        n = inv.invoice_number
        ref = typed.format(n=n, n_lower=n.lower(), n_nodash=n.replace('-', ''), n_spaced=n.replace('-', ' '), n_nodash_lower=n.replace('-', '').lower())
        txn = reconcile_paybill_transaction(paybill(ref=ref, msisdn='254799999999'))     # an unknown phone: only the reference can match
        assert txn.match_status == 'matched' and txn.matched_invoice == inv and txn.match_method == 'reference'

    def test_the_reference_wins_over_the_phone(self, lease, tenant):
        inv = invoice_for(lease, tenant)
        txn = reconcile_paybill_transaction(paybill(ref=inv.invoice_number))
        assert txn.match_method == 'reference'


@pytest.mark.django_db
class TestSenderPhoneFallback:
    def test_unknown_reference_but_known_phone_with_one_open_invoice_matches(self, lease, tenant):
        inv = invoice_for(lease, tenant)
        txn = reconcile_paybill_transaction(paybill(ref='A12', msisdn='254700000003'))     # tenant typed their house number
        assert txn.match_status == 'matched' and txn.matched_invoice == inv and txn.match_method == 'sender_phone'
        inv.refresh_from_db()
        assert inv.status == Invoice.Status.PAID and inv.amount_paid == Decimal('20000')

    def test_no_reference_at_all_still_matches(self, lease, tenant):
        inv = invoice_for(lease, tenant, amount='15000')
        txn = reconcile_paybill_transaction(paybill(amount='15000', ref='', msisdn='254700000003'))
        assert txn.matched_invoice == inv

    def test_a_part_payment_is_applied_to_the_only_open_invoice(self, lease, tenant):
        inv = invoice_for(lease, tenant)
        txn = reconcile_paybill_transaction(paybill(amount='5000', ref='rent', msisdn='254700000003'))
        assert txn.match_status == 'matched'
        inv.refresh_from_db()
        assert inv.amount_paid == Decimal('5000') and inv.status == Invoice.Status.PARTIALLY_PAID

    def test_two_open_invoices_is_ambiguous_so_staff_decide(self, lease, tenant):
        invoice_for(lease, tenant); invoice_for(lease, tenant, amount='3000')
        txn = reconcile_paybill_transaction(paybill(ref='rent', msisdn='254700000003'))
        assert txn.match_status == 'unmatched' and txn.matched_invoice is None

    def test_more_than_is_owed_is_not_guessed(self, lease, tenant):
        invoice_for(lease, tenant, amount='20000')
        txn = reconcile_paybill_transaction(paybill(amount='25000', ref='rent', msisdn='254700000003'))
        assert txn.match_status == 'unmatched'

    def test_a_phone_nobody_owns_is_not_matched(self, lease, tenant):
        invoice_for(lease, tenant)
        assert reconcile_paybill_transaction(paybill(ref='A12', msisdn='254711111111')).match_status == 'unmatched'

    def test_paid_invoices_do_not_count_as_open(self, lease, tenant):
        paid = invoice_for(lease, tenant); paid.status = Invoice.Status.PAID; paid.amount_paid = paid.amount; paid.save()
        assert reconcile_paybill_transaction(paybill(ref='x', msisdn='254700000003')).match_status == 'unmatched'

    def test_safaricom_hashed_phone_numbers_are_understood(self, lease, tenant):
        inv = invoice_for(lease, tenant)
        hashed = hashlib.sha256(b'254700000003').hexdigest()
        txn = reconcile_paybill_transaction(paybill(ref='A12', msisdn=hashed))
        assert txn.matched_invoice == inv and txn.match_method == 'sender_phone'


@pytest.mark.django_db
def test_staff_matching_is_recorded_as_manual(lease, tenant, admin_user):
    inv = invoice_for(lease, tenant); invoice_for(lease, tenant, amount='3000')
    txn = reconcile_paybill_transaction(paybill(ref='x'))
    assert txn.match_status == 'unmatched'
    txn = manually_reconcile_paybill_transaction(txn, inv, admin_user)
    assert txn.match_method == 'manual' and txn.reconciled_by == admin_user


@pytest.mark.django_db
class TestReminderTellsTenantHowToPay:
    @pytest.fixture(autouse=True)
    def quiet(self, monkeypatch):
        monkeypatch.setattr('apps.notifications.services.in_quiet_hours', lambda user, now=None: False)
        monkeypatch.setattr('apps.users.services.send_sms', lambda phone, text: None)

    def due(self, lease, tenant):
        return invoice_for(lease, tenant, due=timezone.localdate() + timedelta(days=3))

    @override_settings(MPESA_ENV='production', MPESA_SHORTCODE='400200')
    def test_live_reminders_give_the_paybill_and_the_account_to_type(self, lease, tenant):
        inv = self.due(lease, tenant)
        send_payment_reminders()
        text = Notification.objects.get(user=tenant).message
        assert 'Paybill 400200' in text and f'Account {inv.invoice_number}' in text

    @override_settings(MPESA_ENV='sandbox', MPESA_SHORTCODE='174379')
    def test_the_sandbox_test_shortcode_is_never_shown_to_real_tenants(self, lease, tenant):
        inv = self.due(lease, tenant)
        send_payment_reminders()
        text = Notification.objects.get(user=tenant).message
        assert '174379' not in text and inv.invoice_number in text
