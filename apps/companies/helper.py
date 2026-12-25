import logging
import os
import re
import secrets

from django.conf import settings
from django.utils import timezone
from django.utils.module_loading import import_string
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from rest_framework import status

from apps.companies.models.operation_model import Car, CarOperation
from apps.notifications.tasks import send_sms_task
from apps.shared.base_exception_class import CustomValidationError
from apps.shared.task_runner import run_task

logger = logging.getLogger(__name__)


def balance_source_value(value):
    """The one ``balance_source`` asked for, or None when not given."""
    if not value:
        return None
    if value not in Car.BalanceSource.values:
        raise CustomValidationError(
            message="مصدر الرصيد غير صحيح",
            code="invalid_balance_source",
            status_code=status.HTTP_400_BAD_REQUEST,
        )
    return value


# The only names export_car_operations gives its files. Downloads accept nothing
# else, so a requested name can never reach outside the requester's folder.
EXPORT_FILENAME_PATTERN = re.compile(r"export_[0-9]{8}_[0-9]{6}_[0-9a-f]{16}\.xlsx")


def export_dir(user_id):
    """Folder of the Excel exports one user made; only that user downloads them."""
    return os.path.join(settings.MEDIA_ROOT, "excel_exports", str(user_id))


def export_path(user_id, filename):
    """Path of the user's export called ``filename``, or None for any other name."""
    if not EXPORT_FILENAME_PATTERN.fullmatch(filename):
        return None
    return os.path.join(export_dir(user_id), filename)


def get_car_operations_data(*args, **kwargs):
    branches = kwargs.get("branches")
    logger.info(
        f"get_car_operations_data called with branches: {branches}, company_id: {kwargs.get('company_id')}"
    )
    if not branches:
        raise CustomValidationError(
            message="Branches are required for this operation with company id {}".format(
                kwargs.get("company_id")
            ),
            status_code=status.HTTP_400_BAD_REQUEST,
        )
    queryset = (
        CarOperation.objects.filter(
            car__branch__in=branches,
            status=CarOperation.OperationStatus.COMPLETED,
        )
        .select_related("car", "driver", "station_branch", "worker", "service")
        .order_by("id")
    ).distinct()
    if kwargs.get("car"):
        queryset = queryset.filter(car_id=kwargs.get("car"))
    balance_source = balance_source_value(kwargs.get("balance_source"))
    if balance_source:
        queryset = queryset.filter(balance_source=balance_source)
    date_from = kwargs.get("date_from")
    if date_from:
        try:
            date_from = timezone.localtime().strptime(date_from, "%Y-%m-%d").date()
            queryset = queryset.filter(start_time__date__gte=date_from)
        except ValueError:
            raise CustomValidationError(
                message="Invalid date from format",
                status_code=status.HTTP_400_BAD_REQUEST,
            )
    date_to = kwargs.get("date_to")
    if date_to:
        try:
            date_to = timezone.localtime().strptime(date_to, "%Y-%m-%d").date()
            queryset = queryset.filter(start_time__date__lte=date_to)
        except ValueError:
            raise CustomValidationError(
                message="Invalid date to format",
                status_code=status.HTTP_400_BAD_REQUEST,
            )
    return queryset


def send_cash_request_otp(instance):
    if settings.MOCK_CASH_OTP:
        logger.info("MOCK_CASH_OTP on: SMS skipped for cash request %s", instance.pk)
        return
    message = "كود استلام طلبك النقدي بمقدار {} هو {}".format(
        instance.amount, instance.otp
    )
    run_task(send_sms_task, message, instance.driver.phone_number)


def export_car_operations(*args, **kwargs):
    branches = kwargs.get("branches")
    logger.info(
        f"export_car_operations called with branches: {branches}, company_id: {kwargs.get('company_id')}"
    )
    wb = Workbook()
    ws = wb.active
    ws.title = "Data Export"
    center_alignment = Alignment(horizontal="center", vertical="center")
    car_filters = {
        "branch__company": kwargs.get("company_id"),
        "operations__status": CarOperation.OperationStatus.COMPLETED,
        "branch__in": kwargs.get("branches", []),
    }
    balance_source = balance_source_value(kwargs.get("balance_source"))
    if balance_source:
        # one filter() call, so status and source must match the same operation
        car_filters["operations__balance_source"] = balance_source
    cars = Car.objects.filter(**car_filters).distinct()
    if kwargs.get("car"):
        cars = cars.filter(id=kwargs.get("car"))
    is_first_car = True

    for car in cars:
        if not is_first_car:
            empty_row = ["", "", "", "", "", "", ""]
            ws.append(empty_row)
            ws.append(empty_row)
        is_first_car = False

        # Row with car number + "العربية"
        car_number_row = [
            "",
            "",
            "",
            str(car.branch.name),
            "الفرع",
            str(car),
            "العربية",
        ]
        ws.append(car_number_row)

        # Style car row: black text + gray background
        bold_font = Font(bold=True, color="000000")  # black text
        car_fill = PatternFill(
            start_color="D9D9D9", end_color="D9D9D9", fill_type="solid"
        )  # gray
        row_index = ws.max_row
        for col in range(1, ws.max_column + 1):
            cell = ws.cell(row=row_index, column=col)
            cell.font = bold_font
            cell.fill = car_fill
            cell.alignment = center_alignment

        # Header row
        operation_export_header = [
            "التكلفة",
            "rate of fuel cons",
            "الوقود المستهلك",
            "عدد كيلو مترات المطروحة",
            "آخر عداد",
            "أول عداد",
            "التاريخ",
        ]
        ws.append(operation_export_header)

        # Style header row (blue background + white bold text)
        header_fill = PatternFill(
            start_color="527993", end_color="527993", fill_type="solid"
        )  # blue
        header_font = Font(bold=True, color="FFFFFF")  # white text
        row_index = ws.max_row
        for col in range(1, ws.max_column + 1):
            cell = ws.cell(row=row_index, column=col)
            cell.font = header_font
            cell.fill = header_fill

        # Data rows (alternate colors)
        kwargs["car"] = car.id
        car_operations = get_car_operations_data(*args, **kwargs)

        light_fill1 = PatternFill(
            start_color="E5E4E0", end_color="E5E4E0", fill_type="solid"
        )  # white
        light_fill2 = PatternFill(
            start_color="FFFDE7", end_color="FFFDE7", fill_type="solid"
        )  # light yellow
        tota_amount = 0
        total_rate = 0
        total_cost = 0
        for idx, row in enumerate(car_operations):
            cleaned_row = [
                f"{row.company_cost} جنيه",
                row.fuel_consumption_rate or 0,
                row.amount,
                (row.car_meter - row.car_first_meter) or 0,
                row.car_meter,
                row.car_first_meter,
                row.created.date(),
            ]
            ws.append(cleaned_row)
            tota_amount += row.amount
            if row.fuel_consumption_rate:
                total_rate += row.fuel_consumption_rate
            total_cost += row.company_cost
            # Apply alternating colors
            row_index = ws.max_row
            fill = light_fill1 if idx % 2 == 0 else light_fill2
            for col in range(1, ws.max_column + 1):
                cell = ws.cell(row=row_index, column=col)
                cell.fill = fill
                cell.alignment = center_alignment
                col_letter = get_column_letter(col)
                current_width = ws.column_dimensions[col_letter].width or 0

                # Check length of current cell value
                if cell.value:
                    length = len(str(cell.value)) + 2  # Add small padding
                    if length > current_width:
                        ws.column_dimensions[col_letter].width = length

        # total row
        total_row = [
            f"{total_cost} جنيه",
            total_rate,
            tota_amount,
            "",
            "",
            "",
            "الاجمالي",
        ]
        ws.append(total_row)
        row_index = ws.max_row
        fill = light_fill1
        for col in range(1, ws.max_column + 1):
            cell = ws.cell(row=row_index, column=col)
            cell.fill = fill
            cell.font = bold_font
            cell.alignment = center_alignment
            cell.border = Border(
                left=Side(border_style="thin", color="000000"),
                right=Side(border_style="thin", color="000000"),
                top=Side(border_style="thin", color="000000"),
                bottom=Side(border_style="thin", color="000000"),
            )
            col_letter = get_column_letter(col)
            current_width = ws.column_dimensions[col_letter].width or 0

            # Check length of current cell value
            if cell.value:
                length = len(str(cell.value)) + 2  # Add small padding
                if length > current_width:
                    ws.column_dimensions[col_letter].width = length
            cell = ws.cell(row=row_index, column=col)
            cell.fill = fill
            cell.font = bold_font
            cell.alignment = center_alignment
            col_letter = get_column_letter(col)
            current_width = ws.column_dimensions[col_letter].width or 0

            # Check length of current cell value
            if cell.value:
                length = len(str(cell.value)) + 2  # Add small padding
                if length > current_width:
                    ws.column_dimensions[col_letter].width = length

    # The random part keeps two exports made in the same second apart and makes
    # the name impossible to guess.
    timestamp = timezone.localtime().strftime("%Y%m%d_%H%M%S")
    filename = f"export_{timestamp}_{secrets.token_hex(8)}.xlsx"
    excel_dir = export_dir(kwargs["user_id"])
    os.makedirs(excel_dir, exist_ok=True)
    filepath = os.path.join(excel_dir, filename)

    # Save workbook
    wb.save(filepath)
    upload_export(filepath, filename)
    return filename


def upload_export(filepath, filename):
    """Run settings.EXPORT_UPLOAD_FUNCTION, if set. Never breaks the export."""
    dotted_path = getattr(settings, "EXPORT_UPLOAD_FUNCTION", None)
    if not dotted_path:
        return None
    try:
        result = import_string(dotted_path)(filepath, filename)
        logger.info("Export %s uploaded: %s", filename, result)
        return result
    except Exception:
        logger.exception("Export upload failed for %s", filename)
        return None
