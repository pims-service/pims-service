import datetime
import io

import pytest
from django.conf import settings
from django.core import mail
from django.core.management import call_command
from django.contrib.auth import get_user_model
from django.utils import timezone

from notifications.models import Notification
from questionnaires.models import Questionnaire, Question, Option, ResponseSet
from questionnaires.serializers import ResponseSetSubmitSerializer, ResponseSetDraftSerializer
from questionnaires.tasks import send_safety_webhook_task, SAFETY_WEBHOOK_RETRY_DELAYS
from celery.exceptions import Retry

User = get_user_model()


@pytest.fixture
def seeded_db(db):
    call_command('seed_longitudinal_scales')
    return True


@pytest.fixture
def participant(db):
    return User.objects.create_user(
        username='flagged_p', email='flagged@test.com', password='pw12345678',
        full_name='Flagged Person', whatsapp_number='+923001234567',
        has_completed_sociodemographic=True,
    )


@pytest.fixture
def staff(db):
    return User.objects.create_user(username='staff1', email='staff@test.com',
                                    password='pw12345678', is_staff=True)


def _battery_payload(item9_score):
    battery = Questionnaire.objects.get(title="Longitudinal Psychometric Scales")
    item_9 = Question.objects.filter(questionnaire=battery, content__icontains="dead").first()
    payload = []
    for q in battery.questions.all():
        if q == item_9:
            payload.append({"question_id": str(q.id),
                            "selected_option_id": str(Option.objects.get(question=q, numeric_value=item9_score).id)})
        elif q.type == 'SCALE':
            payload.append({"question_id": str(q.id), "selected_option_id": str(q.options.first().id)})
    return battery, payload


def _submit(user, item9_score, draft_first=0):
    battery, payload = _battery_payload(item9_score)
    rs = ResponseSet.objects.create(user=user, questionnaire=battery, status='DRAFT', milestone='SIGNUP')
    for _ in range(draft_first):
        s = ResponseSetDraftSerializer(instance=rs, data={"responses_data": payload})
        assert s.is_valid(), s.errors
        s.save()
    s = ResponseSetSubmitSerializer(instance=rs, data={"responses_data": payload})
    assert s.is_valid(), s.errors
    s.save()
    rs.refresh_from_db()
    return rs


@pytest.mark.django_db(transaction=True)
def test_flag_posts_participant_details_to_webhook(seeded_db, participant, staff, safety_webhook_stub):
    rs = _submit(participant, item9_score=2)

    assert safety_webhook_stub.calls == [{
        'participant_id': str(participant.user_id),
        'name': 'Flagged Person',
        'email': 'flagged@test.com',
        'whatsapp': '+923001234567',
        'reason': 'PHQ-9 item 9',
    }]
    assert rs.safety_webhook_queued_at is not None
    assert rs.safety_webhook_sent_at is not None


@pytest.mark.django_db(transaction=True)
def test_repeated_draft_saves_and_submit_send_only_once(seeded_db, participant, staff, safety_webhook_stub):
    _submit(participant, item9_score=2, draft_first=3)
    assert len(safety_webhook_stub.calls) == 1


@pytest.mark.django_db(transaction=True)
def test_sent_even_if_unsubscribed_and_screened_out(seeded_db, participant, staff, safety_webhook_stub):
    participant.email_consent = False
    participant.email_unsubscribed_at = timezone.now()
    participant.is_disqualified = True
    participant.save()

    _submit(participant, item9_score=1)
    assert len(safety_webhook_stub.calls) == 1


@pytest.mark.django_db(transaction=True)
def test_no_flag_no_webhook(seeded_db, participant, staff, safety_webhook_stub):
    _submit(participant, item9_score=0)
    assert safety_webhook_stub.calls == []


def _payload():
    return {'participant_id': '7', 'name': 'N', 'email': 'e@test.com', 'whatsapp': '', 'reason': 'PHQ-9 item 9'}


@pytest.mark.django_db
def test_failed_post_retries_then_emails_support(safety_webhook_stub):
    safety_webhook_stub.fail = True
    mail.outbox.clear()

    # An attempt with retries left schedules a retry and does not email support yet.
    with pytest.raises(Retry):
        send_safety_webhook_task.apply(args=[_payload(), []], retries=0, throw=True)
    assert mail.outbox == []

    # The last attempt failing -> support is told to contact the participant by hand.
    result = send_safety_webhook_task.apply(args=[_payload(), []], retries=len(SAFETY_WEBHOOK_RETRY_DELAYS))
    assert result.result['status'] == 'failed'
    assert len(mail.outbox) == 1
    assert mail.outbox[0].to == [settings.SUPPORT_ADMIN_EMAIL]
    assert 'e@test.com' in mail.outbox[0].body


@pytest.mark.django_db
def test_missing_webhook_url_emails_support(settings, safety_webhook_stub):
    settings.MAKE_SAFETY_WEBHOOK_URL = ''
    mail.outbox.clear()
    result = send_safety_webhook_task.apply(args=[_payload(), []])
    assert result.result['status'] == 'not_configured'
    assert len(mail.outbox) == 1 and mail.outbox[0].to == [settings.SUPPORT_ADMIN_EMAIL]
    assert safety_webhook_stub.calls == []


@pytest.mark.django_db
def test_test_command_posts_test_payload(safety_webhook_stub):
    out = io.StringIO()
    call_command('safety_webhook', 'test', '--email', 'me@test.com', stdout=out)
    assert safety_webhook_stub.calls[0]['participant_id'] == 'TEST-K'
    assert safety_webhook_stub.calls[0]['email'] == 'me@test.com'
    assert 'accepted' in out.getvalue()


def _alert(staff, user, when, reasons="PHQ-9 Item 9 with score 2 (Suicidal Ideation/Self-Harm)"):
    n = Notification.objects.create(
        user=staff, n_type='email', status='sent', scheduled_time=when,
        message=f"CRITICAL SAFETY ALERT: Participant '{user.username}' (ID: {user.user_id}) "
                f"has triggered suicidal risk protocols. Reasons: {reasons}. Immediate clinical follow-up required.",
    )
    Notification.objects.filter(pk=n.pk).update(created_at=when)


@pytest.mark.django_db
def test_backfill_sends_once_per_participant_flagged_since_cutoff(seeded_db, participant, staff, safety_webhook_stub):
    cutoff = timezone.now() - datetime.timedelta(hours=6)
    battery = Questionnaire.objects.get(title="Longitudinal Psychometric Scales")
    rs = ResponseSet.objects.create(user=participant, questionnaire=battery, milestone='SIGNUP',
                                    suicide_risk_triggered=True, safety_webhook_queued_at=timezone.now())
    _alert(staff, participant, cutoff + datetime.timedelta(hours=1))
    _alert(staff, participant, cutoff + datetime.timedelta(hours=2),
           reasons="SIDAS Total with score 25 (High suicide risk)")

    earlier = User.objects.create_user(username='earlier', email='earlier@test.com', password='pw12345678')
    _alert(staff, earlier, cutoff - datetime.timedelta(hours=1))  # before cut-off: not sent

    since = cutoff.isoformat()
    call_command('safety_webhook', 'backfill', '--since', since, stdout=io.StringIO())
    assert safety_webhook_stub.calls == []  # dry run by default

    call_command('safety_webhook', 'backfill', '--since', since, '--send', stdout=io.StringIO())
    assert len(safety_webhook_stub.calls) == 1
    assert safety_webhook_stub.calls[0]['email'] == 'flagged@test.com'
    assert safety_webhook_stub.calls[0]['reason'] == 'PHQ-9 item 9, SIDAS total'
    rs.refresh_from_db()
    assert rs.safety_webhook_sent_at is not None

    # Running it again doesn't resend.
    call_command('safety_webhook', 'backfill', '--since', since, '--send', stdout=io.StringIO())
    assert len(safety_webhook_stub.calls) == 1
