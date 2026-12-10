import calendar
from datetime import date
from decimal import Decimal
from io import BytesIO
import uuid
import sqlalchemy as sa
from sqlalchemy.orm import joinedload
from extensions import db
from app.models.billing import MonthlyBill, Payment
from app.models.dairy import Customer, MilkType, StaffAssignment, StaffProfile
from app.models.delivery import DailyConsumption
from app.services.customer_service import compute_customer_outstanding_balances_bulk
from app.services.staff_service import get_bulk_staff_daily_stats
from app.utils.money import compute_daily_charge, quantize_money
from app.utils.timezone import business_today

INR_FMT = "₹#,##0.00"
LITRE_FMT = "0.000"


def _build_workbook(
    *,
    title: str,
    subtitle: str,
    headers: list[str],
    rows: list[list],
    currency_cols: set[int] | None = None,
    litre_cols: set[int] | None = None,
    totals_row: list | None = None,
) -> bytes:
    import openpyxl
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    HEADER_FILL = PatternFill("solid", fgColor="13603E")
    TOTAL_FILL = PatternFill("solid", fgColor="D7F2E2")
    HEADER_FONT = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    TITLE_FONT = Font(name="Calibri", size=14, bold=True, color="13603E")
    SUBTITLE_FONT = Font(name="Calibri", size=10, italic=True, color="475569")
    BOLD_FONT = Font(name="Calibri", size=10, bold=True)
    THIN_BORDER = Border(
        left=Side(style="thin", color="CBD5E1"),
        right=Side(style="thin", color="CBD5E1"),
        top=Side(style="thin", color="CBD5E1"),
        bottom=Side(style="thin", color="CBD5E1"),
    )

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Report"
    ws.views.sheetView[0].showGridLines = True

    col_count = max(len(headers), 1)
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=col_count)
    ws.cell(row=1, column=1, value=title).font = TITLE_FONT

    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=col_count)
    ws.cell(row=2, column=1, value=subtitle).font = SUBTITLE_FONT

    header_row_idx = 4
    for col_idx, heading in enumerate(headers, start=1):
        cell = ws.cell(row=header_row_idx, column=col_idx, value=heading)
        cell.font = HEADER_FONT
        cell.fill = HEADER_FILL
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = THIN_BORDER
    ws.row_dimensions[header_row_idx].height = 24

    currency_cols = currency_cols or set()
    litre_cols = litre_cols or set()

    for r_offset, row_values in enumerate(rows, start=1):
        r_idx = header_row_idx + r_offset
        for c_idx, val in enumerate(row_values, start=1):
            cell = ws.cell(row=r_idx, column=c_idx, value=val)
            cell.border = THIN_BORDER
            if c_idx in currency_cols and isinstance(val, (int, float, Decimal)):
                cell.number_format = INR_FMT
                cell.alignment = Alignment(horizontal="right")
            elif c_idx in litre_cols and isinstance(val, (int, float, Decimal)):
                cell.number_format = LITRE_FMT
                cell.alignment = Alignment(horizontal="right")

    last_data_row = header_row_idx + len(rows)
    if totals_row:
        tot_idx = last_data_row + 1
        for c_idx, val in enumerate(totals_row, start=1):
            cell = ws.cell(row=tot_idx, column=c_idx, value=val)
            cell.font = BOLD_FONT
            cell.fill = TOTAL_FILL
            cell.border = THIN_BORDER
            if c_idx in currency_cols and isinstance(val, (int, float, Decimal)):
                cell.number_format = INR_FMT
                cell.alignment = Alignment(horizontal="right")
            elif c_idx in litre_cols and isinstance(val, (int, float, Decimal)):
                cell.number_format = LITRE_FMT
                cell.alignment = Alignment(horizontal="right")

    if rows:
        ws.auto_filter.ref = f"A{header_row_idx}:{get_column_letter(col_count)}{last_data_row}"
    ws.freeze_panes = f"A{header_row_idx + 1}"

    for c_idx in range(1, col_count + 1):
        col_letter = get_column_letter(c_idx)
        max_len = len(str(headers[c_idx - 1]))
        for r_idx in range(header_row_idx + 1, header_row_idx + len(rows) + 2):
            v = ws.cell(row=r_idx, column=c_idx).value
            if v is not None:
                max_len = max(max_len, len(str(v)))
        ws.column_dimensions[col_letter].width = min(max(max_len + 4, 12), 42)

    out = BytesIO()
    wb.save(out)
    return out.getvalue()


def generate_excel_report(
    report_type: str,
    *,
    target_date: date | None = None,
    year: int | None = None,
    month: int | None = None,
    staff_id: uuid.UUID | None = None,
) -> tuple[bytes, str]:
    today = business_today()
    ref_date = target_date or today
    ref_year = year or ref_date.year
    ref_month = month or ref_date.month
    _, last_day = calendar.monthrange(ref_year, ref_month)
    month_start = date(ref_year, ref_month, 1)
    month_end = date(ref_year, ref_month, last_day)

    if report_type in ("daily_delivery", "morning_delivery", "evening_delivery"):
        session_filter = (
            "morning"
            if report_type == "morning_delivery"
            else "evening" if report_type == "evening_delivery" else None
        )
        stmt = (
            sa.select(DailyConsumption)
            .options(
                joinedload(DailyConsumption.customer).joinedload(Customer.milk_type),
                joinedload(DailyConsumption.staff),
            )
            .where(DailyConsumption.delivery_date == ref_date)
            .order_by(DailyConsumption.session.asc(), DailyConsumption.created_at.asc())
        )
        if session_filter:
            stmt = stmt.where(DailyConsumption.session == session_filter)
        if staff_id:
            stmt = stmt.where(DailyConsumption.staff_id == staff_id)

        records = db.session.scalars(stmt).all()
        rows = []
        total_litres = Decimal("0.000")
        total_amount = Decimal("0.00")
        for r in records:
            litres = Decimal(r.quantity_ml) / Decimal(1000)
            charge = compute_daily_charge(r.quantity_ml, r.applicable_price_per_litre)
            total_litres += litres
            total_amount += charge
            rows.append(
                [
                    r.delivery_date.isoformat(),
                    r.session.title(),
                    r.customer.customer_code if r.customer else "",
                    r.customer.full_name if r.customer else "",
                    r.customer.area if r.customer else "",
                    r.customer.milk_type.name if r.customer and r.customer.milk_type else "",
                    r.staff.full_name if r.staff else "Admin",
                    r.status.replace("_", " ").title(),
                    float(litres),
                    float(r.applicable_price_per_litre),
                    float(charge),
                ]
            )
        title_map = {
            "daily_delivery": "Daily Milk Delivery Report",
            "morning_delivery": "Morning Milk Delivery Report",
            "evening_delivery": "Evening Milk Delivery Report",
        }
        content = _build_workbook(
            title=f"Bill My Milk – {title_map[report_type]}",
            subtitle=f"Delivery Date: {ref_date.isoformat()}",
            headers=[
                "Date",
                "Session",
                "Customer Code",
                "Customer Name",
                "Area",
                "Milk Type",
                "Staff",
                "Status",
                "Quantity (L)",
                "Rate / L (₹)",
                "Amount (₹)",
            ],
            rows=rows,
            litre_cols={9},
            currency_cols={10, 11},
            totals_row=[
                "TOTAL",
                "",
                "",
                f"{len(rows)} entries",
                "",
                "",
                "",
                "",
                float(total_litres),
                "",
                float(total_amount),
            ],
        )
        return content, f"bill_my_milk_{report_type}_{ref_date.isoformat()}.xlsx"

    if report_type == "monthly_consumption":
        customers = db.session.scalars(
            sa.select(Customer)
            .options(joinedload(Customer.milk_type))
            .order_by(Customer.full_name.asc())
        ).all()
        agg_rows = db.session.execute(
            sa.select(
                DailyConsumption.customer_id,
                DailyConsumption.session,
                sa.func.coalesce(sa.func.sum(DailyConsumption.quantity_ml), 0),
                sa.func.coalesce(
                    sa.func.sum(
                        sa.func.round(
                            sa.cast(DailyConsumption.quantity_ml, sa.Numeric(14, 4))
                            * DailyConsumption.applicable_price_per_litre
                            / sa.literal(1000),
                            2,
                        )
                    ),
                    0,
                ),
            )
            .where(
                DailyConsumption.delivery_date >= month_start,
                DailyConsumption.delivery_date <= month_end,
            )
            .group_by(DailyConsumption.customer_id, DailyConsumption.session)
        ).all()
        cust_agg: dict[uuid.UUID, dict] = {}
        for cid, sess, sum_ml, sum_chg in agg_rows:
            bucket = cust_agg.setdefault(cid, {"morning": 0, "evening": 0, "charges": Decimal("0.00")})
            bucket[sess] += int(sum_ml or 0)
            bucket["charges"] += quantize_money(sum_chg)

        rows = []
        grand_litres = Decimal("0.000")
        grand_charges = Decimal("0.00")
        for c in customers:
            bucket = cust_agg.get(c.id)
            m_ml = bucket["morning"] if bucket else 0
            e_ml = bucket["evening"] if bucket else 0
            tot_ml = m_ml + e_ml
            charges = bucket["charges"] if bucket else Decimal("0.00")
            litres = Decimal(tot_ml) / Decimal(1000)
            grand_litres += litres
            grand_charges += charges
            rows.append(
                [
                    c.customer_code,
                    c.full_name,
                    c.whatsapp_number,
                    c.area or "",
                    c.milk_type.name if c.milk_type else "",
                    float(Decimal(m_ml) / Decimal(1000)),
                    float(Decimal(e_ml) / Decimal(1000)),
                    float(litres),
                    float(charges),
                ]
            )
        content = _build_workbook(
            title="Bill My Milk – Monthly Customer Consumption Report",
            subtitle=f"Billing Period: {ref_year}-{ref_month:02d}",
            headers=[
                "Customer Code",
                "Customer Name",
                "WhatsApp",
                "Area",
                "Milk Type",
                "Morning (L)",
                "Evening (L)",
                "Total (L)",
                "Milk Charges (₹)",
            ],
            rows=rows,
            litre_cols={6, 7, 8},
            currency_cols={9},
            totals_row=[
                "TOTAL",
                f"{len(rows)} customers",
                "",
                "",
                "",
                "",
                "",
                float(grand_litres),
                float(grand_charges),
            ],
        )
        return content, f"bill_my_milk_monthly_consumption_{ref_year}_{ref_month:02d}.xlsx"

    if report_type == "customer_billing":
        bills = db.session.scalars(
            sa.select(MonthlyBill)
            .options(joinedload(MonthlyBill.customer))
            .where(
                MonthlyBill.billing_year == ref_year,
                MonthlyBill.billing_month == ref_month,
                MonthlyBill.is_current.is_(True),
            )
            .order_by(MonthlyBill.invoice_number.asc())
        ).all()
        rows = []
        tot_litres = Decimal("0.000")
        tot_charges = Decimal("0.00")
        tot_due = Decimal("0.00")
        for b in bills:
            tot_litres += b.total_litres
            tot_charges += b.milk_charges
            tot_due += b.balance_due
            rows.append(
                [
                    b.invoice_number,
                    b.customer.customer_code if b.customer else "",
                    b.customer.full_name if b.customer else "",
                    b.status.title(),
                    float(b.total_litres),
                    float(b.milk_charges),
                    float(b.previous_balance),
                    float(b.adjustments_amount),
                    float(b.amount_paid),
                    float(b.balance_due),
                    b.payment_status.replace("_", " ").title(),
                ]
            )
        content = _build_workbook(
            title="Bill My Milk – Customer-Wise Billing Report",
            subtitle=f"Billing Period: {ref_year}-{ref_month:02d}",
            headers=[
                "Invoice No",
                "Customer Code",
                "Customer Name",
                "Bill State",
                "Total Litres",
                "Milk Charges (₹)",
                "Previous Bal (₹)",
                "Adjustments (₹)",
                "Paid (₹)",
                "Balance Due (₹)",
                "Payment Status",
            ],
            rows=rows,
            litre_cols={5},
            currency_cols={6, 7, 8, 9, 10},
            totals_row=[
                "TOTAL",
                "",
                f"{len(rows)} invoices",
                "",
                float(tot_litres),
                float(tot_charges),
                "",
                "",
                "",
                float(tot_due),
                "",
            ],
        )
        return content, f"bill_my_milk_customer_billing_{ref_year}_{ref_month:02d}.xlsx"

    if report_type == "payment_collection":
        payments = db.session.scalars(
            sa.select(Payment)
            .options(joinedload(Payment.customer), joinedload(Payment.target_bill))
            .where(
                Payment.payment_date >= month_start,
                Payment.payment_date <= month_end,
                Payment.is_voided.is_(False),
            )
            .order_by(Payment.payment_date.asc(), Payment.created_at.asc())
        ).all()
        rows = []
        total_collected = Decimal("0.00")
        for p in payments:
            total_collected += quantize_money(p.amount)
            rows.append(
                [
                    p.payment_number,
                    p.payment_date.isoformat(),
                    p.customer.customer_code if p.customer else "",
                    p.customer.full_name if p.customer else "",
                    p.payment_method.upper(),
                    p.reference_id or "",
                    p.target_bill.invoice_number if p.target_bill else "Account FIFO",
                    float(p.amount),
                    p.notes or "",
                ]
            )
        content = _build_workbook(
            title="Bill My Milk – Payment Collection Report",
            subtitle=f"Collection Month: {ref_year}-{ref_month:02d}",
            headers=[
                "Payment No",
                "Payment Date",
                "Customer Code",
                "Customer Name",
                "Method",
                "Reference ID",
                "Applied To",
                "Amount (₹)",
                "Notes",
            ],
            rows=rows,
            currency_cols={8},
            totals_row=[
                "TOTAL",
                "",
                "",
                f"{len(rows)} payments",
                "",
                "",
                "",
                float(total_collected),
                "",
            ],
        )
        return content, f"bill_my_milk_payment_collection_{ref_year}_{ref_month:02d}.xlsx"

    if report_type == "pending_balances":
        customers = db.session.scalars(
            sa.select(Customer).order_by(Customer.full_name.asc())
        ).all()
        balances_map = compute_customer_outstanding_balances_bulk(customers)
        assign_rows = db.session.execute(
            sa.select(StaffAssignment.customer_id, StaffProfile.full_name)
            .join(StaffProfile, StaffProfile.id == StaffAssignment.staff_id)
            .where(StaffAssignment.is_active.is_(True))
        ).all()
        staff_name_by_cust = {cid: sname for cid, sname in assign_rows}
        rows = []
        total_outstanding = Decimal("0.00")
        for c in customers:
            bal = balances_map.get(c.id, Decimal("0.00"))
            if bal > Decimal("0.00"):
                total_outstanding += bal
                rows.append(
                    [
                        c.customer_code,
                        c.full_name,
                        c.whatsapp_number,
                        c.area or "",
                        staff_name_by_cust.get(c.id, "Unassigned"),
                        "Active" if c.is_active else "Inactive",
                        float(bal),
                    ]
                )
        content = _build_workbook(
            title="Bill My Milk – Customer Pending Balances Report",
            subtitle=f"As of {today.isoformat()}",
            headers=[
                "Customer Code",
                "Customer Name",
                "WhatsApp",
                "Area",
                "Assigned Staff",
                "Account Status",
                "Outstanding Balance (₹)",
            ],
            rows=rows,
            currency_cols={7},
            totals_row=[
                "TOTAL",
                f"{len(rows)} accounts due",
                "",
                "",
                "",
                "",
                float(total_outstanding),
            ],
        )
        return content, f"bill_my_milk_pending_balances_{today.isoformat()}.xlsx"

    if report_type == "staff_performance":
        staff_list = db.session.scalars(
            sa.select(StaffProfile).order_by(StaffProfile.full_name.asc())
        ).all()
        daily_stats_map = {
            row["staff_id"]: row for row in get_bulk_staff_daily_stats(staff_list, ref_date)
        }
        month_rows = db.session.execute(
            sa.select(
                DailyConsumption.staff_id,
                sa.func.coalesce(sa.func.sum(DailyConsumption.quantity_ml), 0),
            )
            .where(
                DailyConsumption.staff_id.isnot(None),
                DailyConsumption.delivery_date >= month_start,
                DailyConsumption.delivery_date <= month_end,
            )
            .group_by(DailyConsumption.staff_id)
        ).all()
        month_ml_by_staff = {sid: int(val or 0) for sid, val in month_rows}

        rows = []
        total_litres = Decimal("0.000")
        for s in staff_list:
            daily = daily_stats_map[str(s.id)]
            month_ml = month_ml_by_staff.get(s.id, 0)
            month_litres = Decimal(month_ml) / Decimal(1000)
            total_litres += month_litres
            rows.append(
                [
                    s.full_name,
                    s.phone,
                    s.assigned_area or "",
                    daily["assigned_customers"],
                    daily["morning_completed"],
                    daily["evening_completed"],
                    daily["pending_entries"],
                    daily["completion_percentage"],
                    float(Decimal(daily["total_ml"]) / Decimal(1000)),
                    float(month_litres),
                ]
            )
        content = _build_workbook(
            title="Bill My Milk – Staff Performance Report",
            subtitle=f"Date: {ref_date.isoformat()} | Month: {ref_year}-{ref_month:02d}",
            headers=[
                "Staff Name",
                "Phone",
                "Assigned Area",
                "Assigned Customers",
                "Morning Done",
                "Evening Done",
                "Pending Today",
                "Completion %",
                "Today Litres (L)",
                "Month Litres (L)",
            ],
            rows=rows,
            litre_cols={9, 10},
            totals_row=[
                "TOTAL",
                "",
                "",
                "",
                "",
                "",
                "",
                "",
                "",
                float(total_litres),
            ],
        )
        return content, f"bill_my_milk_staff_performance_{ref_year}_{ref_month:02d}.xlsx"

    if report_type == "milk_type_totals":
        milk_types = db.session.scalars(sa.select(MilkType).order_by(MilkType.name.asc())).all()
        mt_rows = db.session.execute(
            sa.select(
                Customer.milk_type_id,
                DailyConsumption.session,
                sa.func.count(DailyConsumption.id),
                sa.func.coalesce(sa.func.sum(DailyConsumption.quantity_ml), 0),
                sa.func.coalesce(
                    sa.func.sum(
                        sa.func.round(
                            sa.cast(DailyConsumption.quantity_ml, sa.Numeric(14, 4))
                            * DailyConsumption.applicable_price_per_litre
                            / sa.literal(1000),
                            2,
                        )
                    ),
                    0,
                ),
            )
            .join(Customer, Customer.id == DailyConsumption.customer_id)
            .where(
                DailyConsumption.delivery_date >= month_start,
                DailyConsumption.delivery_date <= month_end,
            )
            .group_by(Customer.milk_type_id, DailyConsumption.session)
        ).all()
        mt_agg: dict[uuid.UUID, dict] = {}
        for mt_id, sess, cnt, sum_ml, sum_rev in mt_rows:
            b = mt_agg.setdefault(mt_id, {"cnt": 0, "morning": 0, "evening": 0, "rev": Decimal("0.00")})
            b["cnt"] += int(cnt or 0)
            b[sess] += int(sum_ml or 0)
            b["rev"] += quantize_money(sum_rev)

        rows = []
        grand_litres = Decimal("0.000")
        grand_revenue = Decimal("0.00")
        for mt in milk_types:
            b = mt_agg.get(mt.id)
            m_ml = b["morning"] if b else 0
            e_ml = b["evening"] if b else 0
            tot_ml = m_ml + e_ml
            rev = b["rev"] if b else Decimal("0.00")
            litres = Decimal(tot_ml) / Decimal(1000)
            grand_litres += litres
            grand_revenue += rev
            rows.append(
                [
                    mt.code,
                    mt.name,
                    float(mt.default_price_per_litre),
                    b["cnt"] if b else 0,
                    float(Decimal(m_ml) / Decimal(1000)),
                    float(Decimal(e_ml) / Decimal(1000)),
                    float(litres),
                    float(rev),
                ]
            )
        content = _build_workbook(
            title="Bill My Milk – Milk Type Totals Report",
            subtitle=f"Period: {ref_year}-{ref_month:02d}",
            headers=[
                "Code",
                "Milk Type",
                "Default Rate (₹)",
                "Deliveries",
                "Morning (L)",
                "Evening (L)",
                "Total (L)",
                "Revenue (₹)",
            ],
            rows=rows,
            currency_cols={3, 8},
            litre_cols={5, 6, 7},
            totals_row=[
                "TOTAL",
                "",
                "",
                "",
                "",
                "",
                float(grand_litres),
                float(grand_revenue),
            ],
        )
        return content, f"bill_my_milk_milk_type_totals_{ref_year}_{ref_month:02d}.xlsx"

    raise ValueError(f"Unsupported report type: {report_type}")
