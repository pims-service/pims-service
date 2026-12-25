"""SMTP connections per email category.

Everything uses the main account (EMAIL_HOST_USER) by default. Bulk reminder emails go through
the separate reminder account when REMINDER_EMAIL_HOST_USER / _PASSWORD are set, so a busy
reminder day can never hold back sign-up codes on the main account's daily quota.
"""
from django.conf import settings
from django.core.mail import get_connection


def reminder_connection():
    """Connection for bulk reminders, or None (= the default connection) when not configured."""
    user = getattr(settings, 'REMINDER_EMAIL_HOST_USER', '')
    password = getattr(settings, 'REMINDER_EMAIL_HOST_PASSWORD', '')
    if user and password:
        return get_connection(username=user, password=password)
    return None
