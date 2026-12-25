"""
Safety webhook: when a participant is flagged for suicide risk (PHQ-9 item 9,
SIDAS item 3, SIDAS total), POST their details to the Make webhook, which emails
them the helpline message. Sent for every flag, regardless of email consent,
unsubscribe or screen-out status: this is a safety message.

The webhook URL is a server-side secret (settings.MAKE_SAFETY_WEBHOOK_URL).
"""
import json
import logging
import urllib.error
import urllib.request

from django.conf import settings

logger = logging.getLogger(__name__)

REQUEST_TIMEOUT_SECONDS = 15


class WebhookNotConfigured(Exception):
    pass


def build_payload(*, participant_id, name, email, whatsapp, reason):
    return {
        'participant_id': str(participant_id),
        'name': name or '',
        'email': email or '',
        'whatsapp': whatsapp or '',
        'reason': reason,
    }


def payload_for_user(user, reason):
    return build_payload(
        participant_id=user.user_id,
        name=user.full_name or user.display_name,
        email=user.email,
        whatsapp=user.whatsapp_number,
        reason=reason,
    )


def post_payload(payload):
    """POST the payload as JSON. Raises on a missing URL, network error or non-2xx."""
    url = getattr(settings, 'MAKE_SAFETY_WEBHOOK_URL', '')
    if not url:
        raise WebhookNotConfigured('MAKE_SAFETY_WEBHOOK_URL is not set')
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode('utf-8'),
        headers={'Content-Type': 'application/json'},
        method='POST',
    )
    with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT_SECONDS) as resp:
        status = resp.status
        body = resp.read(500).decode('utf-8', errors='replace')
    if not 200 <= status < 300:
        raise urllib.error.HTTPError(url, status, body, None, None)
    return status, body


def email_support_about_failure(payload, error):
    """Tell the team inbox the helpline email could not be triggered, so they send it by hand."""
    from django.core.mail import EmailMultiAlternatives

    body = (
        "URGENT: the safety webhook to Make FAILED after retries, so this flagged participant "
        "has NOT been sent the helpline email automatically. Please contact them manually.\n\n"
        f"Participant ID: {payload.get('participant_id')}\n"
        f"Name: {payload.get('name')}\n"
        f"Email: {payload.get('email')}\n"
        f"WhatsApp: {payload.get('whatsapp')}\n"
        f"Reason: {payload.get('reason')}\n\n"
        f"Error: {error}\n"
    )
    try:
        EmailMultiAlternatives(
            subject='[Psycheversity] URGENT: safety helpline email NOT sent (webhook failed)',
            body=body,
            from_email=settings.DEFAULT_FROM_EMAIL,
            to=[settings.SUPPORT_ADMIN_EMAIL],
        ).send(fail_silently=False)
    except Exception:
        logger.exception(
            'Could not email support about failed safety webhook for participant %s',
            payload.get('participant_id'),
        )
