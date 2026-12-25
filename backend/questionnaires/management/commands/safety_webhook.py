"""
Safety webhook utilities.

  manage.py safety_webhook test --email someone@example.com [--name ..] [--whatsapp ..] [--participant-id TEST-K]
      POSTs one test payload to the Make webhook right now and prints the result.

  manage.py safety_webhook backfill --since 2026-12-08T12:19+05:00 [--send]
      Lists everyone flagged since the given time who has not been sent the webhook,
      one entry per participant. Dry run unless --send is given; with --send each
      participant is queued once (same retry + support-email handling as live flags).
"""
import re

from django.core.management.base import BaseCommand, CommandError
from django.utils.dateparse import parse_datetime

ALERT_PREFIX = 'CRITICAL SAFETY ALERT: Participant'
ALERT_ID_RE = re.compile(r"\(ID: (\d+)\)")
REASON_LABELS = [
    ('PHQ-9 Item 9', 'PHQ-9 item 9'),
    ('SIDAS Item 3', 'SIDAS item 3'),
    ('SIDAS Total', 'SIDAS total'),
]


def short_reasons_from_alert(message):
    return [short for long, short in REASON_LABELS if long in message]


class Command(BaseCommand):
    help = 'Test the Make safety webhook, or backfill participants flagged since a given time.'

    def add_arguments(self, parser):
        sub = parser.add_subparsers(dest='action', required=True)

        t = sub.add_parser('test')
        t.add_argument('--email', required=True)
        t.add_argument('--name', default='Test participant')
        t.add_argument('--whatsapp', default='')
        t.add_argument('--participant-id', default='TEST-K')
        t.add_argument('--reason', default='PHQ-9 item 9')

        b = sub.add_parser('backfill')
        b.add_argument('--since', required=True, help='ISO datetime with offset, e.g. 2026-12-08T12:19+05:00')
        b.add_argument('--send', action='store_true', help='Actually send (default is a dry run)')

    def handle(self, *args, **opts):
        if opts['action'] == 'test':
            return self._test(opts)
        return self._backfill(opts)

    def _test(self, opts):
        from questionnaires.safety_webhook import build_payload, post_payload

        payload = build_payload(
            participant_id=opts['participant_id'], name=opts['name'], email=opts['email'],
            whatsapp=opts['whatsapp'], reason=opts['reason'],
        )
        try:
            status, body = post_payload(payload)
        except Exception as exc:
            raise CommandError(f'Test POST failed: {exc}')
        self.stdout.write(f'Test POST accepted: HTTP {status} {body[:200]!r} '
                          f'(participant_id={payload["participant_id"]})')

    def _backfill(self, opts):
        from django.contrib.auth import get_user_model
        from notifications.models import Notification
        from questionnaires.models import ResponseSet
        from questionnaires.safety_webhook import payload_for_user
        from questionnaires.tasks import send_safety_webhook_task

        since = parse_datetime(opts['since'])
        if since is None or since.tzinfo is None:
            raise CommandError('--since must be an ISO datetime with a UTC offset, e.g. 2026-12-08T12:19+05:00')

        # The admin alert notification is the record of when each flag happened.
        alerts = (Notification.objects
                  .filter(created_at__gte=since, message__startswith=ALERT_PREFIX)
                  .order_by('created_at')
                  .values_list('message', 'created_at'))
        first_flag, reasons = {}, {}
        for message, created_at in alerts:
            m = ALERT_ID_RE.search(message)
            if not m:
                continue
            uid = int(m.group(1))
            first_flag.setdefault(uid, created_at)
            for r in short_reasons_from_alert(message):
                if r not in reasons.setdefault(uid, []):
                    reasons[uid].append(r)

        User = get_user_model()
        users = User.objects.in_bulk(list(first_flag))
        queued = skipped = 0
        for uid, flagged_at in sorted(first_flag.items(), key=lambda kv: kv[1]):
            user = users.get(uid)
            if user is None:
                self.stdout.write(f'  skip {uid}: account no longer exists')
                skipped += 1
                continue
            flagged_sets = ResponseSet.objects.filter(user=user, suicide_risk_triggered=True)
            if flagged_sets.filter(safety_webhook_sent_at__isnull=False).exists():
                self.stdout.write(f'  skip {uid}: already sent')
                skipped += 1
                continue
            reason = ', '.join(reasons.get(uid) or ['PHQ-9 item 9'])
            self.stdout.write(f'  {"SEND" if opts["send"] else "would send"} {uid}  '
                              f'flagged {flagged_at:%Y-%m-%d %H:%M} UTC  reason: {reason}')
            if opts['send']:
                rs_ids = [str(pk) for pk in flagged_sets.values_list('pk', flat=True)]
                send_safety_webhook_task.delay(payload_for_user(user, reason), rs_ids)
                queued += 1

        self.stdout.write(f'{len(first_flag)} flagged participant(s) since {since.isoformat()}; '
                          f'{"queued " + str(queued) if opts["send"] else "dry run, nothing sent"}; '
                          f'skipped {skipped}.')
