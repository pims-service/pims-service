"""Reminder emails use the separate reminder SMTP account; everything else stays on the main one."""
from unittest import mock

import pytest
from django.core import mail
from django.core.mail import get_connection as real_get_connection
from django.test import override_settings
from django.utils import timezone

from emails.booster_tasks import send_daily_nudge_email_task
from emails.connections import reminder_connection
from notifications.models import Notification
from notifications.tasks import send_notification
from users.tasks import send_otp_email_task

REMINDER = {'REMINDER_EMAIL_HOST_USER': 'reminder-login', 'REMINDER_EMAIL_HOST_PASSWORD': 'not-a-real-key'}


@pytest.fixture
def spy():
    """Records every reminder-account connection request (still delivers to the locmem outbox)."""
    with mock.patch('emails.connections.get_connection', side_effect=real_get_connection) as m:
        yield m


def _reminder_calls(spy):
    return [c for c in spy.call_args_list if c.kwargs.get('username') == 'reminder-login']


def _email_notification(user, message):
    return Notification.objects.create(
        user=user, n_type='email', message=message, scheduled_time=timezone.now(), status='pending',
    )


def test_reminder_connection_falls_back_to_default_when_unset():
    with override_settings(REMINDER_EMAIL_HOST_USER='', REMINDER_EMAIL_HOST_PASSWORD=''):
        assert reminder_connection() is None


@pytest.mark.django_db
@override_settings(**REMINDER)
def test_daily_nudge_uses_reminder_account(spy, test_user):
    send_daily_nudge_email_task(test_user.id, wave='w1', phase=1, day_in_phase=1)
    assert len(mail.outbox) == 1
    assert len(_reminder_calls(spy)) == 1


@pytest.mark.django_db
@override_settings(**REMINDER)
def test_reflection_reminders_use_reminder_account(spy, test_user):
    for message in ("Time for today's reflection", "Evening reflection reminder",
                    "We noticed you missed your reflection for a couple of days."):
        send_notification(_email_notification(test_user, message).id)
    assert len(mail.outbox) == 3
    assert len(_reminder_calls(spy)) == 3


@pytest.mark.django_db
@override_settings(**REMINDER)
def test_otp_and_assessment_reminders_stay_on_main_account(spy, test_user):
    send_otp_email_task('someone@example.com', '123456')
    send_notification(_email_notification(test_user, 'Your 7-day assessment is due.').id)
    assert len(mail.outbox) == 2
    assert _reminder_calls(spy) == []
