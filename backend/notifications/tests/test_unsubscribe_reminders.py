"""Unsubscribed participants get no automatic reminder emails (only codes, ticket replies, reports)."""
from datetime import timedelta
from unittest.mock import patch

import pytest
from django.core import mail
from django.core.cache import cache
from django.utils import timezone

from emails.booster_tasks import (
    send_daily_nudge_email_task,
    send_phase_complete_email_task,
    send_phase_invite_email_task,
)
from notifications.models import Notification
from notifications.tasks import (
    check_and_send_daily_reminders,
    send_longitudinal_milestone_reminders,
    send_notification,
)
from users.models import User


@pytest.fixture(autouse=True)
def clear_cache():
    cache.clear()
    yield
    cache.clear()


def _participant(username, group, unsubscribed, days_since_onboarding=0):
    user = User.objects.create_user(
        username=username, email=f"{username}@test.com", password="pwd", full_name="Sara Ahmed",
        group=group, has_completed_sociodemographic=True,
        onboarding_completed_at=timezone.now() - timedelta(days=days_since_onboarding),
    )
    if unsubscribed:
        user.set_email_consent(False)
    return user


@pytest.mark.django_db
@patch('notifications.tasks.send_notification.delay')
def test_daily_reminders_skip_unsubscribed(mock_delay, test_group, test_phase):
    subscribed = _participant("sub", test_group, unsubscribed=False)
    unsubscribed = _participant("unsub", test_group, unsubscribed=True)

    check_and_send_daily_reminders(reminder_type='evening')

    assert Notification.objects.filter(user=subscribed).exists()
    assert not Notification.objects.filter(user=unsubscribed).exists()


@pytest.mark.django_db
@patch('notifications.tasks.send_notification.delay')
def test_assessment_due_reminders_skip_unsubscribed(mock_delay, test_group):
    subscribed = _participant("sub7", test_group, unsubscribed=False, days_since_onboarding=7)
    unsubscribed = _participant("unsub7", test_group, unsubscribed=True, days_since_onboarding=7)

    send_longitudinal_milestone_reminders()

    assert Notification.objects.filter(user=subscribed, message__icontains="7-day").exists()
    assert not Notification.objects.filter(user=unsubscribed).exists()


@pytest.mark.django_db
@pytest.mark.parametrize("message", [
    "Good evening! You haven't completed your daily reflection yet. There's still time!",
    "Reminder: Your 7-day post-test assessment is overdue. Please complete it at your earliest convenience.",
])
def test_queued_reminder_is_not_sent_after_unsubscribing(test_group, message):
    user = _participant("late_unsub", test_group, unsubscribed=False)
    n = Notification.objects.create(user=user, n_type='email', message=message,
                                    scheduled_time=timezone.now(), status='pending')
    user.set_email_consent(False)  # unsubscribes after the reminder was queued

    result = send_notification(n.id)

    assert result['status'] == 'skipped'
    assert len(mail.outbox) == 0
    n.refresh_from_db()
    assert n.status == 'failed'
    assert n.message.endswith("(skipped: unsubscribed)")


@pytest.mark.django_db
def test_reminder_still_sent_to_subscribed(test_group):
    user = _participant("still_sub", test_group, unsubscribed=False)
    n = Notification.objects.create(
        user=user, n_type='email', scheduled_time=timezone.now(), status='pending',
        message="Reminder: Your 7-day post-test assessment is overdue. Please complete it at your earliest convenience.",
    )

    assert send_notification(n.id)['status'] == 'sent'
    assert len(mail.outbox) == 1


@pytest.mark.django_db
def test_booster_nudge_and_phase_invite_skip_unsubscribed(test_group):
    user = _participant("boost_unsub", test_group, unsubscribed=True)

    nudge = send_daily_nudge_email_task(user.user_id, wave='PRE_T1', phase=1, day_in_phase=2)
    invite = send_phase_invite_email_task(user.user_id, 'phase_2')

    assert nudge == {'status': 'skipped', 'reason': 'unsubscribed'}
    assert invite == {'status': 'skipped', 'reason': 'unsubscribed'}
    assert len(mail.outbox) == 0


@pytest.mark.django_db
def test_phase_complete_email_still_sent_when_unsubscribed(test_group):
    """Not a reminder: it confirms what they finished (and can carry their certificate)."""
    user = _participant("done_unsub", test_group, unsubscribed=True)

    assert send_phase_complete_email_task(user.user_id, 'phase_1_complete')['status'] == 'sent'
    assert len(mail.outbox) == 1


@pytest.mark.django_db
def test_resubscribing_turns_reminders_back_on(test_group):
    user = _participant("resub", test_group, unsubscribed=True)
    assert not user.accepts_reminder_emails
    user.set_email_consent(True)
    assert user.accepts_reminder_emails
