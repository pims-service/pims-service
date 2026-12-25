from django.db import migrations, models
from django.utils import timezone


def mark_existing_flags_handled(apps, schema_editor):
    """Response sets flagged before this deploy must not be sent again by the
    live trigger if the participant re-saves the draft. Participants flagged
    since the cut-off are sent once by `manage.py safety_webhook backfill`,
    which selects by flag time, not by these fields."""
    ResponseSet = apps.get_model('questionnaires', 'ResponseSet')
    ResponseSet.objects.filter(
        suicide_risk_triggered=True, safety_webhook_queued_at__isnull=True
    ).update(safety_webhook_queued_at=timezone.now())


class Migration(migrations.Migration):

    dependencies = [
        ('questionnaires', '0014_permareportlog'),
    ]

    operations = [
        migrations.AddField(
            model_name='responseset',
            name='safety_webhook_queued_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='responseset',
            name='safety_webhook_sent_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.RunPython(mark_existing_flags_handled, migrations.RunPython.noop),
    ]
