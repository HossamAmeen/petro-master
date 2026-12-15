from django.db import models
from django_extensions.db.models import TimeStampedModel


class ConfigrationsModel(models.Model):
    term_conditions = models.TextField()
    privacy_policy = models.TextField()
    about_us = models.TextField()
    faq = models.TextField()
    app_version = models.CharField(max_length=255, default="1.0.0")
    company_support_email = models.EmailField(null=True, blank=True)
    company_support_phone = models.CharField(max_length=255, null=True, blank=True)
    company_support_address = models.TextField(null=True, blank=True)
    company_support_name = models.CharField(max_length=255, null=True, blank=True)
    station_support_email = models.EmailField(null=True, blank=True)
    station_support_phone = models.CharField(max_length=255, null=True, blank=True)
    station_support_address = models.TextField(null=True, blank=True)
    station_support_name = models.CharField(max_length=255, null=True, blank=True)
    whatsapp_number = models.CharField(max_length=150, null=True, blank=True)
    telegram_link = models.URLField(null=True, blank=True)
    facebook_link = models.URLField(null=True, blank=True)
    instagram_link = models.URLField(null=True, blank=True)
    twitter_link = models.URLField(null=True, blank=True)
    x_link = models.URLField(null=True, blank=True)
    youtube_link = models.URLField(null=True, blank=True)
    linkedin_link = models.URLField(null=True, blank=True)
    android_app_link = models.URLField(null=True, blank=True)
    ios_app_link = models.URLField(null=True, blank=True)


class Slider(models.Model):
    name = models.CharField(max_length=255, default="")
    image = models.FileField()
    order = models.IntegerField(default=0)


class CompanySnapshot(TimeStampedModel):
    """A company's balances and reconciliation at one moment.

    Written by the ``generate_company_snapshots`` command, or for one company
    from the Django admin's add form (``CompanySnapshotAdmin``). Never changed
    after it is written; read-only in the dashboard API.
    ``difference`` is what the reconciliation moved since the company's
    previous snapshots: net non-internal transactions minus the completed
    operations' and the not-rejected cash requests' company cost minus every
    balance the company still holds,
    minus the sum of the previous snapshots' differences. So a company whose
    live difference is still 500 after a snapshot of 500 gets 0.
    """

    company = models.ForeignKey(
        "companies.Company", on_delete=models.CASCADE, related_name="snapshots"
    )
    branches_count = models.PositiveIntegerField(default=0)
    cars_count = models.PositiveIntegerField(default=0)
    company_balance = models.DecimalField(max_digits=16, decimal_places=2)
    branches_balance = models.DecimalField(max_digits=16, decimal_places=2)
    cars_balance = models.DecimalField(max_digits=16, decimal_places=2)
    total_balance = models.DecimalField(max_digits=16, decimal_places=2)
    net_transactions = models.DecimalField(max_digits=16, decimal_places=2)
    total_company_cost = models.DecimalField(max_digits=16, decimal_places=2)
    cash_requests_cost = models.DecimalField(max_digits=16, decimal_places=2, default=0)
    difference = models.DecimalField(max_digits=16, decimal_places=2)

    class Meta:
        ordering = ["-created", "-id"]
        indexes = [models.Index(fields=["company", "-created"])]

    def __str__(self):
        return f"{self.company} @ {self.created:%Y-%m-%d %H:%M}"


class StationSnapshot(TimeStampedModel):
    """A station's balances and reconciliation at one moment.

    Written by the ``generate_station_snapshots`` command, or for one station
    from the Django admin's add form (``StationSnapshotAdmin``). Never changed
    after it is written; read-only in the dashboard API.
    ``difference`` is what the reconciliation moved since the station's
    previous snapshots: the live reconciliation difference (see
    ``collect_station_reconciliation``) minus the sum of their differences.
    """

    station = models.ForeignKey(
        "stations.Station", on_delete=models.CASCADE, related_name="snapshots"
    )
    branches_count = models.PositiveIntegerField(default=0)
    station_balance = models.DecimalField(max_digits=16, decimal_places=2)
    branches_balance = models.DecimalField(max_digits=16, decimal_places=2)
    total_balance = models.DecimalField(max_digits=16, decimal_places=2)
    net_transactions = models.DecimalField(max_digits=16, decimal_places=2)
    total_station_cost = models.DecimalField(max_digits=16, decimal_places=2)
    cash_requests_cost = models.DecimalField(max_digits=16, decimal_places=2)
    difference = models.DecimalField(max_digits=16, decimal_places=2)

    class Meta:
        ordering = ["-created", "-id"]
        indexes = [models.Index(fields=["station", "-created"])]

    def __str__(self):
        return f"{self.station} @ {self.created:%Y-%m-%d %H:%M}"
