from apps.companies.models.company_models import Car, Company, CompanyBranch
from apps.shared.locks import lock_rows


def lock_car_for_spending(car_id):
    """Lock the car's company, its branch and the car, in that order, and
    return the car read after the locks are held.

    Whichever of them ``balance_source`` makes pay is then safe to check and
    charge: a concurrent operation or transfer on the same money waits for
    this transaction to commit. Must run inside ``transaction.atomic()``.
    """
    while True:
        company_id, branch_id = Car.objects.values_list(
            "branch__company_id", "branch_id"
        ).get(pk=car_id)
        lock_rows(Company, company_id)
        lock_rows(CompanyBranch, branch_id)
        lock_rows(Car, car_id)
        car = Car.objects.select_related("branch__company").get(pk=car_id)
        # the car moved to another branch before its row was locked: the
        # locks above guard the wrong money, so take the right ones
        if car.branch_id == branch_id and car.branch.company_id == company_id:
            return car
