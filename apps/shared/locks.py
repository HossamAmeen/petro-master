"""Row locks for code that reads a balance and then acts on it.

Every money path locks rows in the same order, so two requests can never wait
on each other in a cycle:

1. the record being processed (operation, cash request, khazna transaction),
2. company -> company branch -> car,
3. station -> station branch.

A lock is held until the surrounding transaction commits, so these helpers
must run inside ``transaction.atomic()``. On SQLite (the test database)
``select_for_update`` is ignored; the race tests run on PostgreSQL.
"""

from django.db import transaction


def lock_rows(model, *pks):
    """``SELECT ... FOR UPDATE`` the rows of ``model`` with these primary keys,
    in primary-key order, until the current transaction ends."""
    if not transaction.get_connection().in_atomic_block:
        raise transaction.TransactionManagementError(
            "lock_rows() must run inside transaction.atomic()."
        )
    ids = sorted({pk for pk in pks if pk is not None})
    if ids:
        list(
            model.objects.select_for_update()
            .filter(pk__in=ids)
            .order_by("pk")
            .values_list("pk", flat=True)
        )


def locked_status(row):
    """``row``'s stored ``status``, with the row locked until the transaction
    ends: two requests finishing the same pending record run one after the
    other, and the second sees it is no longer pending."""
    if not transaction.get_connection().in_atomic_block:
        raise transaction.TransactionManagementError(
            "locked_status() must run inside transaction.atomic()."
        )
    return (
        type(row)
        .objects.select_for_update()
        .values_list("status", flat=True)
        .get(pk=row.pk)
    )
