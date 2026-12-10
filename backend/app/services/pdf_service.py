from io import BytesIO
from pathlib import Path
import sqlalchemy as sa
from extensions import db
from app.models.billing import InvoiceFileRecord, MonthlyBill
from app.storage import get_invoice_storage
from app.utils.money import format_inr
from app.utils.timezone import business_today

MONTH_NAMES = [
    "",
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
]


def _pdf_currency(amount) -> str:
    # Helvetica does not include Unicode U+20B9; use 'Rs.' with Indian grouping
    return f"Rs. {format_inr(amount, include_symbol=False)}"


def render_invoice_pdf_bytes(bill: MonthlyBill) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    BRAND_GREEN = colors.HexColor("#13603E")
    BRAND_LIGHT = colors.HexColor("#EEF7F1")
    BORDER_GRAY = colors.HexColor("#CBD5E1")
    SLATE_DARK = colors.HexColor("#0F172A")
    SLATE_MUTED = colors.HexColor("#475569")

    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=15 * mm,
        rightMargin=15 * mm,
        topMargin=14 * mm,
        bottomMargin=14 * mm,
        title=f"Bill My Milk Invoice {bill.invoice_number}",
    )

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "DFTitle",
        parent=styles["Heading1"],
        fontName="Helvetica-Bold",
        fontSize=16,
        textColor=colors.white,
        spaceAfter=2,
    )
    subtitle_style = ParagraphStyle(
        "DFSub",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=8.5,
        textColor=colors.HexColor("#D7F2E2"),
    )
    section_style = ParagraphStyle(
        "DFSection",
        parent=styles["Heading3"],
        fontName="Helvetica-Bold",
        fontSize=10,
        textColor=BRAND_GREEN,
        spaceBefore=6,
        spaceAfter=4,
    )
    normal_style = ParagraphStyle(
        "DFNormal",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=8.5,
        leading=12,
        textColor=SLATE_DARK,
    )
    muted_style = ParagraphStyle(
        "DFMuted",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=8,
        leading=11,
        textColor=SLATE_MUTED,
    )

    biz = bill.business_snapshot or {}
    cust = bill.customer_snapshot or {}
    dairy_name = biz.get("dairy_name") or "Bill My Milk"
    tagline = biz.get("tagline") or "Smart Milk Billing & Delivery Management"
    biz_contact_parts = [
        p
        for p in [
            biz.get("address"),
            f"Phone: {biz['phone']}" if biz.get("phone") else None,
            f"Email: {biz['email']}" if biz.get("email") else None,
            f"GSTIN: {biz['gst_number']}" if biz.get("gst_number") else None,
        ]
        if p
    ]
    biz_contact_str = " | ".join(biz_contact_parts) or "Fresh Daily Farm Supply"

    elements = []

    # Header Banner
    header_tbl = Table(
        [
            [
                Paragraph(f"{dairy_name}", title_style),
                Paragraph(
                    f"<b>TAX / MILK INVOICE</b><br/>{bill.invoice_number}",
                    ParagraphStyle(
                        "InvRight",
                        parent=normal_style,
                        alignment=2,
                        textColor=colors.white,
                        fontSize=10,
                    ),
                ),
            ],
            [
                Paragraph(f"{tagline}<br/>{biz_contact_str}", subtitle_style),
                Paragraph(
                    f"Status: {bill.payment_status.replace('_', ' ').upper()}",
                    ParagraphStyle(
                        "InvStatus",
                        parent=subtitle_style,
                        alignment=2,
                        fontName="Helvetica-Bold",
                    ),
                ),
            ],
        ],
        colWidths=[115 * mm, 65 * mm],
    )
    header_tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), BRAND_GREEN),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 10),
                ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                ("TOPPADDING", (0, 0), (-1, 0), 10),
                ("BOTTOMPADDING", (0, -1), (-1, -1), 10),
            ]
        )
    )
    elements.append(header_tbl)
    elements.append(Spacer(1, 5 * mm))

    # Customer & Invoice Metadata Grid
    cust_name = cust.get("full_name") or (bill.customer.full_name if bill.customer else "")
    cust_phone = cust.get("whatsapp_number") or (
        bill.customer.whatsapp_number if bill.customer else ""
    )
    cust_addr = cust.get("address") or (bill.customer.address if bill.customer else "")
    milk_type_name = cust.get("milk_type_name") or "Milk"
    period_label = f"{MONTH_NAMES[bill.billing_month]} {bill.billing_year}"
    invoice_date = (
        bill.finalized_at.date().isoformat()
        if bill.finalized_at
        else business_today().isoformat()
    )

    meta_tbl = Table(
        [
            [
                Paragraph(
                    f"<b>Billed To:</b><br/>"
                    f"<b>{cust_name}</b> ({cust.get('customer_code', '')})<br/>"
                    f"Phone / WhatsApp: {cust_phone}<br/>"
                    f"Address: {cust_addr}<br/>"
                    f"Milk Type: {milk_type_name}",
                    normal_style,
                ),
                Paragraph(
                    f"<b>Invoice Details:</b><br/>"
                    f"Invoice No: <b>{bill.invoice_number}</b><br/>"
                    f"Billing Period: <b>{period_label}</b><br/>"
                    f"Invoice Date: {invoice_date}<br/>"
                    f"Due Date: <b>{bill.due_date.isoformat()}</b><br/>"
                    f"Bill State: {bill.status.upper()} (v{bill.version})",
                    normal_style,
                ),
            ]
        ],
        colWidths=[95 * mm, 85 * mm],
    )
    meta_tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), BRAND_LIGHT),
                ("BOX", (0, 0), (-1, -1), 0.6, BORDER_GRAY),
                ("LINEBEFORE", (1, 0), (1, -1), 0.6, BORDER_GRAY),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
                ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                ("TOPPADDING", (0, 0), (-1, -1), 7),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
            ]
        )
    )
    elements.append(meta_tbl)
    elements.append(Spacer(1, 5 * mm))

    # Daily Consumption Table
    elements.append(Paragraph("Daily Delivery Breakdown", section_style))
    rows = [
        [
            "Date",
            "Morning (L)",
            "Evening (L)",
            "Total (L)",
            "Rate / L",
            "Daily Charge",
        ]
    ]
    for item in bill.items:
        m_str = (
            "Not Taken"
            if item.morning_status == "not_taken"
            else f"{item.morning_ml / 1000:.3f}"
        )
        e_str = (
            "Not Taken"
            if item.evening_status == "not_taken"
            else f"{item.evening_ml / 1000:.3f}"
        )
        rows.append(
            [
                item.delivery_date.isoformat(),
                m_str,
                e_str,
                f"{item.total_ml / 1000:.3f}",
                _pdf_currency(item.applicable_price_per_litre),
                _pdf_currency(item.daily_charge),
            ]
        )

    if len(rows) == 1:
        rows.append(["No recorded deliveries in this period", "-", "-", "0.000", "-", "Rs. 0.00"])

    rows.append(
        [
            "TOTAL",
            "",
            "",
            f"{bill.total_litres:.3f} L",
            "",
            _pdf_currency(bill.milk_charges),
        ]
    )

    items_tbl = Table(
        rows,
        colWidths=[28 * mm, 28 * mm, 28 * mm, 28 * mm, 32 * mm, 36 * mm],
        repeatRows=1,
    )
    items_tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), BRAND_GREEN),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 8),
                ("ALIGN", (1, 0), (-1, -1), "RIGHT"),
                ("ALIGN", (0, 0), (0, -1), "LEFT"),
                ("GRID", (0, 0), (-1, -1), 0.4, BORDER_GRAY),
                ("ROWBACKGROUNDS", (0, 1), (-1, -2), [colors.white, colors.HexColor("#F8FAFC")]),
                ("BACKGROUND", (0, -1), (-1, -1), BRAND_LIGHT),
                ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    elements.append(items_tbl)
    elements.append(Spacer(1, 5 * mm))

    # Financial Summary & Payment Instructions
    summary_rows = [
        ["Total Milk Supplied", f"{bill.total_litres:.3f} Litres"],
        ["Current Period Milk Charges", _pdf_currency(bill.milk_charges)],
        ["Previous Outstanding Balance", _pdf_currency(bill.previous_balance)],
        ["Adjustments / Discounts", _pdf_currency(bill.adjustments_amount)],
        ["Payments Received / Credited", f"- {_pdf_currency(bill.amount_paid)}"],
        ["FINAL AMOUNT DUE", _pdf_currency(bill.balance_due)],
    ]
    summary_tbl = Table(summary_rows, colWidths=[60 * mm, 40 * mm])
    summary_tbl.setStyle(
        TableStyle(
            [
                ("FONTNAME", (0, 0), (-1, -2), "Helvetica"),
                ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -2), 8.5),
                ("FONTSIZE", (0, -1), (-1, -1), 10),
                ("BACKGROUND", (0, -1), (-1, -1), BRAND_GREEN),
                ("TEXTCOLOR", (0, -1), (-1, -1), colors.white),
                ("ALIGN", (1, 0), (1, -1), "RIGHT"),
                ("BOX", (0, 0), (-1, -1), 0.6, BORDER_GRAY),
                ("LINEABOVE", (0, -1), (-1, -1), 0.8, BRAND_GREEN),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
                ("RIGHTPADDING", (0, 0), (-1, -1), 8),
            ]
        )
    )

    pay_lines = ["<b>Payment Instructions</b>"]
    if biz.get("upi_id"):
        payee = f" ({biz['upi_payee_name']})" if biz.get("upi_payee_name") else ""
        pay_lines.append(f"UPI ID: <b>{biz['upi_id']}</b>{payee}")
    if biz.get("bank_details"):
        pay_lines.append(f"Bank: {biz['bank_details']}")
    if biz.get("payment_instructions"):
        pay_lines.append(biz["payment_instructions"])

    footer_grid = Table(
        [
            [
                Paragraph("<br/>".join(pay_lines), muted_style),
                summary_tbl,
            ]
        ],
        colWidths=[80 * mm, 100 * mm],
    )
    footer_grid.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
            ]
        )
    )
    elements.append(footer_grid)
    elements.append(Spacer(1, 5 * mm))
    elements.append(
        Paragraph(
            "Bill My Milk – Smart Milk Billing & Delivery Management",
            muted_style,
        )
    )

    doc.build(elements)
    return buffer.getvalue()


def ensure_invoice_pdf_generated(bill: MonthlyBill, *, force_regenerate: bool = False) -> InvoiceFileRecord:
    existing = db.session.scalar(
        sa.select(InvoiceFileRecord).where(InvoiceFileRecord.bill_id == bill.id)
    )
    if existing is not None and not force_regenerate:
        return existing

    pdf_bytes = render_invoice_pdf_bytes(bill)
    safe_filename = f"{bill.invoice_number}.pdf"
    object_key = f"invoices/{bill.billing_year}/{bill.billing_month:02d}/{safe_filename}"

    storage = get_invoice_storage()
    meta = storage.put_bytes(object_key, pdf_bytes, content_type="application/pdf")

    if existing is None:
        existing = InvoiceFileRecord(
            bill_id=bill.id,
            storage_backend=meta["storage_backend"],
            object_key=meta["object_key"],
            file_name=safe_filename,
            content_type="application/pdf",
            file_size_bytes=meta["file_size_bytes"],
            sha256_checksum=meta["sha256_checksum"],
        )
        db.session.add(existing)
    else:
        existing.storage_backend = meta["storage_backend"]
        existing.object_key = meta["object_key"]
        existing.file_name = safe_filename
        existing.file_size_bytes = meta["file_size_bytes"]
        existing.sha256_checksum = meta["sha256_checksum"]

    db.session.flush()
    return existing


def get_invoice_pdf_bytes(bill: MonthlyBill) -> tuple[bytes, str]:
    record = ensure_invoice_pdf_generated(bill)
    storage = get_invoice_storage()
    try:
        content = storage.get_bytes(record.object_key)
    except FileNotFoundError:
        record = ensure_invoice_pdf_generated(bill, force_regenerate=True)
        content = storage.get_bytes(record.object_key)
    return content, record.file_name


def get_invoice_signed_url(bill: MonthlyBill, expires_in: int = 300) -> str | None:
    record = ensure_invoice_pdf_generated(bill)
    storage = get_invoice_storage()
    return storage.create_signed_download_url(
        record.object_key, record.file_name, expires_in=expires_in
    )
