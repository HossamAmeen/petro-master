"""Store each company snapshot's difference net of the earlier ones.

Snapshots used to store the live reconciliation difference. A new snapshot now
stores that difference minus the sum of the company's previous snapshots, so
the existing rows are rewritten the same way: each one keeps only what moved
since the snapshot before it. Summing a company's snapshots still gives its
latest live difference, so going back restores the old values.
"""

from django.db import migrations

BATCH = 500


def _rewrite(apps, to_delta):
    CompanySnapshot = apps.get_model("configrations", "CompanySnapshot")
    company_ids = (
        CompanySnapshot.objects.order_by()
        .values_list("company_id", flat=True)
        .distinct()
    )
    for company_id in company_ids.iterator():
        snapshots = list(
            CompanySnapshot.objects.filter(company_id=company_id).order_by(
                "created", "id"
            )
        )
        running = 0
        for snapshot in snapshots:
            if to_delta:
                # stored value is the live total; keep what is new since the last
                live_total = snapshot.difference
                snapshot.difference = live_total - running
                running = live_total
            else:
                running += snapshot.difference
                snapshot.difference = running
        CompanySnapshot.objects.bulk_update(
            snapshots, ["difference"], batch_size=BATCH
        )


def forwards(apps, schema_editor):
    _rewrite(apps, to_delta=True)


def backwards(apps, schema_editor):
    _rewrite(apps, to_delta=False)


class Migration(migrations.Migration):

    dependencies = [
        ("configrations", "0009_stationsnapshot"),
    ]

    operations = [
        migrations.RunPython(forwards, backwards),
    ]
