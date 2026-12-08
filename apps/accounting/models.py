from django.db import models, transaction
from django.db.models import F

from apps.utilities.models.abstract_base_model import AbstractBaseModel


def current_balance(holder):
    """``holder``'s balance read from its row, so a pending ``F()`` expression
    or a stale instance never leaks into what is stored."""
    return (
        type(holder)
        .objects.filter(pk=holder.pk)
        .values_list("balance", flat=True)
        .first()
    )


class KhaznaTransaction(AbstractBaseModel):
    class TransactionStatus(models.TextChoices):
        PENDING = "pending", ("Pending")
        APPROVED = "approved", ("Approved")
        DECLINED = "declined", ("Declined")

    class TransactionMethod(models.TextChoices):
        BANK = "bank", ("Bank")
        INSTAPAY = "instapay", ("Instapay")
        CASH = "cash", ("Cash")
        WALLET = "wallet", ("Wallet")

    is_incoming = models.BooleanField(
        help_text="True if money came into the khazna;" "False if it went out.",
        null=True,
        blank=True,
    )
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    status = models.CharField(
        max_length=20,
        choices=TransactionStatus.choices,
        default=TransactionStatus.PENDING,
    )
    reviewed_by = models.JSONField(default=list, blank=True)
    reference_code = models.CharField(
        max_length=100, unique=True, help_text="If there was invoice or receipt code"
    )
    description = models.TextField(null=True, blank=True)
    method = models.CharField(
        max_length=20, choices=TransactionMethod.choices, default=TransactionMethod.CASH
    )
    approved_at = models.DateTimeField(null=True, blank=True)
    photo = models.ImageField(
        upload_to="kazna_transaction_photos/", null=True, blank=True
    )
    is_unpaid = models.BooleanField(
        default=False, help_text="True if the transaction hasn't been paid yet."
    )
    is_internal = models.BooleanField(
        default=False, help_text="True if the transaction is internal."
    )
    balance_after = models.DecimalField(
        max_digits=16,
        decimal_places=2,
        null=True,
        blank=True,
        help_text="Balance of the account this transaction moved, right after it. "
        "Empty for transactions that moved no balance yet (pending, declined) "
        "and for rows written before this was recorded.",
    )

    def __str__(self):
        return f"{'IN' if self.is_incoming else 'OUT'} | {self.amount} | {self.reference_code}"  # noqa

    def _move_balance(self, destination):
        """
        Apply this transaction's amount to ``destination``'s balance.

        The database computes the new balance from the value stored in the row,
        not from the one this process read earlier, and only the balance column
        is written. So two requests moving money at the same time both land
        instead of the later one overwriting the earlier, and neither of them
        reverts a concurrent edit to the rest of the row.
        """
        shift = -self.amount if self.is_incoming else self.amount
        # One transaction, so the UPDATE's row lock is still held when the new
        # balance is read back: no other move can land in between, and
        # ``balance_after`` is exactly the balance this move produced.
        with transaction.atomic():
            type(destination).objects.filter(pk=destination.pk).update(
                balance=F("balance") + shift
            )
            # Callers go on using the instance they handed in, so bring its
            # stale balance back in line with the row.
            destination.refresh_from_db(fields=["balance"])
            # the column lives on the parent table, whose id is the child's pk
            self.balance_after = destination.balance
            KhaznaTransaction.objects.filter(pk=self.pk).update(
                balance_after=self.balance_after
            )
        return destination.balance


class CompanyKhaznaTransaction(KhaznaTransaction):
    class ForWhat(models.TextChoices):
        BRANCH = "Branch"
        CAR = "Car"
        DRIVER = "Driver"

    company = models.ForeignKey("companies.Company", on_delete=models.PROTECT)
    company_branch = models.ForeignKey(
        "companies.CompanyBranch", on_delete=models.PROTECT, null=True
    )
    for_what = models.CharField(
        max_length=20,
        choices=ForWhat.choices,
        default=ForWhat.BRANCH,
        null=True,
        blank=True,
    )

    def __str__(self):
        return f"{'IN' if self.is_incoming else 'OUT'} | {self.amount} | {self.reference_code}"  # noqa

    class Meta:
        verbose_name = "Company Khazna Transaction"
        verbose_name_plural = "Company Khazna Transactions"

    def update_company_balance(self, destination):
        """Move this transaction's amount on a company's or a branch's balance."""
        return self._move_balance(destination)


class StationKhaznaTransaction(KhaznaTransaction):
    station = models.ForeignKey("stations.Station", on_delete=models.PROTECT)
    station_branch = models.ForeignKey(
        "stations.StationBranch",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
    )

    def __str__(self):
        return f"{'IN' if self.is_incoming else 'OUT'} | {self.amount} | {self.reference_code}"  # noqa

    class Meta:
        verbose_name = "Station Khazna Transaction"
        verbose_name_plural = "Station Khazna Transactions"

    def update_station_balance(self, destination):
        """Move this transaction's amount on a station's or a branch's balance."""
        return self._move_balance(destination)
