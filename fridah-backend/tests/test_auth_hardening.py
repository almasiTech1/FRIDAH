import re
from unittest import mock

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import override_settings

from apps.users import services
from apps.users.models import User


@pytest.mark.django_db
class TestOTP:
    def test_codes_use_the_secure_generator_and_are_six_digits(self, tenant):
        with mock.patch('apps.users.services.send_sms'):
            codes = [services.generate_otp(tenant, 'login').code for _ in range(50)]
        assert all(re.fullmatch(r'[1-9]\d{5}', c) for c in codes)
        assert len(set(codes)) > 40                                   # not a constant or a tiny range

    def test_the_insecure_random_module_is_not_used_for_codes(self):
        import inspect
        src = inspect.getsource(services.generate_otp)
        assert 'random.' not in src and 'secrets.' in src

    def test_verification_still_works_and_is_single_use(self, tenant):
        with mock.patch('apps.users.services.send_sms'):
            otp = services.generate_otp(tenant, 'login')
        assert services.verify_otp(tenant, 'wrong1', 'login')[0] is False
        assert services.verify_otp(tenant, otp.code, 'login')[0] is True
        assert services.verify_otp(tenant, otp.code, 'login')[0] is False

    def test_too_many_guesses_lock_the_code(self, tenant):
        with mock.patch('apps.users.services.send_sms'):
            otp = services.generate_otp(tenant, 'login')
        for _ in range(6):
            services.verify_otp(tenant, '000000', 'login')
        ok, msg = services.verify_otp(tenant, otp.code, 'login')
        assert ok is False and 'Too many attempts' in msg


@pytest.mark.django_db
class TestDemoSeederIsHarmlessOnALiveSystem:
    @override_settings(DEBUG=False)
    def test_refuses_to_run_when_debug_is_off(self):
        with pytest.raises(CommandError, match='Refusing to run'):
            call_command('seed_demo_users')
        assert not User.objects.filter(email='admin@fridah.co.ke').exists()

    @override_settings(DEBUG=False)
    def test_a_real_admin_on_that_email_keeps_their_password(self):
        real = User.objects.create_user(username='boss', email='admin@fridah.co.ke', password='Real-Secret-9!x', role='admin', phone_number='+254700123456')
        with pytest.raises(CommandError):
            call_command('seed_demo_users')
        real.refresh_from_db()
        assert real.check_password('Real-Secret-9!x') and not real.check_password('Fridah@2026')

    @override_settings(DEBUG=True)
    def test_still_works_for_local_development(self):
        call_command('seed_demo_users')
        assert User.objects.filter(email='admin@fridah.co.ke', is_superuser=True).exists()
