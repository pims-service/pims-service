from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone
from rest_framework import status

from users.models import EmailVerificationOTP, Role, User
from users.views import OTP_MAX_PER_EMAIL_PER_HOUR, OTP_MAX_PER_IP_PER_HOUR


def _payload(email, otp, username="otpuser"):
    return {
        "username": username, "full_name": "Otp User", "email": email,
        "password": "password123!", "confirm_password": "password123!",
        "whatsapp_number": "+1234567800", "date_of_birth": "1990-01-01",
        "consent_agreed": True, "consent_version": "1.0", "otp": otp,
    }


@pytest.mark.django_db
def test_older_code_still_works_after_resend(api_client):
    Role.objects.get_or_create(name='Participant')
    EmailVerificationOTP.objects.create(email="otp@example.com", otp="111111")
    EmailVerificationOTP.objects.create(email="otp@example.com", otp="222222")  # the "resend"

    response = api_client.post(reverse('register'), _payload("otp@example.com", "111111"))

    assert response.status_code == status.HTTP_201_CREATED
    # Every outstanding code for the address is spent, so neither can be reused.
    assert not EmailVerificationOTP.objects.filter(email="otp@example.com", is_verified=False).exists()


@pytest.mark.django_db
def test_wrong_and_expired_codes_are_rejected(api_client):
    Role.objects.get_or_create(name='Participant')
    old = EmailVerificationOTP.objects.create(email="late@example.com", otp="333333")
    EmailVerificationOTP.objects.filter(pk=old.pk).update(created_at=timezone.now() - timedelta(minutes=11))

    wrong = api_client.post(reverse('register'), _payload("late@example.com", "999999", "late1"))
    assert wrong.status_code == status.HTTP_400_BAD_REQUEST
    assert 'Invalid' in str(wrong.data['otp'])

    expired = api_client.post(reverse('register'), _payload("late@example.com", "333333", "late2"))
    assert expired.status_code == status.HTTP_400_BAD_REQUEST
    assert 'expired' in str(expired.data['otp'])
    assert not User.objects.filter(email="late@example.com").exists()


@pytest.mark.django_db
def test_send_otp_limits_codes_per_email(api_client):
    url = reverse('send_otp')
    for _ in range(OTP_MAX_PER_EMAIL_PER_HOUR):
        assert api_client.post(url, {"email": "spam@example.com"}).status_code == status.HTTP_200_OK
    blocked = api_client.post(url, {"email": "spam@example.com"})
    assert blocked.status_code == status.HTTP_429_TOO_MANY_REQUESTS
    assert 'Spam' in str(blocked.data['email'])
    assert EmailVerificationOTP.objects.filter(email="spam@example.com").count() == OTP_MAX_PER_EMAIL_PER_HOUR
    # A different address is not affected.
    assert api_client.post(url, {"email": "other@example.com"}).status_code == status.HTTP_200_OK


@pytest.mark.django_db
def test_send_otp_limits_codes_per_ip(api_client):
    url = reverse('send_otp')
    for i in range(OTP_MAX_PER_IP_PER_HOUR):
        res = api_client.post(url, {"email": f"ip{i}@example.com"}, HTTP_X_REAL_IP="203.0.113.7")
        assert res.status_code == status.HTTP_200_OK
    blocked = api_client.post(url, {"email": "ip_last@example.com"}, HTTP_X_REAL_IP="203.0.113.7")
    assert blocked.status_code == status.HTTP_429_TOO_MANY_REQUESTS
    # Another client IP still gets codes.
    other = api_client.post(url, {"email": "ip_last@example.com"}, HTTP_X_REAL_IP="203.0.113.8")
    assert other.status_code == status.HTTP_200_OK


@pytest.mark.django_db
def test_signup_logs_the_new_user_straight_in(api_client):
    """Sign-up returns the same tokens + user info as login, so the app skips the login page."""
    Role.objects.get_or_create(name='Participant')
    EmailVerificationOTP.objects.create(email="auto@example.com", otp="444444")

    response = api_client.post(reverse('register'), _payload("auto@example.com", "444444", "autouser"))

    assert response.status_code == status.HTTP_201_CREATED
    assert response.data['access'] and response.data['refresh']
    assert response.data['user']['username'] == "autouser"
    assert response.data['user']['role'] == "Participant"
    assert response.data['user']['has_completed_sociodemographic'] is False
    assert 'password' not in response.data

    api_client.credentials(HTTP_AUTHORIZATION=f"Bearer {response.data['access']}")
    profile = api_client.get(reverse('profile'))
    assert profile.status_code == status.HTTP_200_OK
    assert profile.data['username'] == "autouser"
