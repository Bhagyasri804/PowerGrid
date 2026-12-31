"""PDF bill generation service using ReportLab."""

import io
import json
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle


NAVY = colors.HexColor("#172B4D")
ELECTRIC = colors.HexColor("#315FCA")
LIGHT_BG = colors.HexColor("#F4F7FB")
BORDER = colors.HexColor("#D8E1EE")
MUTED = colors.HexColor("#5E6C84")
SUCCESS = colors.HexColor("#0F766E")
DANGER = colors.HexColor("#B91C1C")


def generate_bill_pdf(bill_row, payments: list, currency_prefix: str = "Rs. ") -> io.BytesIO:
    """Build a clean PDF electricity bill in memory and return BytesIO buffer."""
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=16 * mm,
        rightMargin=16 * mm,
        topMargin=14 * mm,
        bottomMargin=14 * mm,
        title=f"PowerGrid Bill {bill_row['bill_number']}",
    )

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "PGTitle",
        parent=styles["Heading1"],
        fontName="Helvetica-Bold",
        fontSize=20,
        textColor=colors.white,
        spaceAfter=2,
    )
    subtitle_style = ParagraphStyle(
        "PGSubtitle",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=9,
        textColor=colors.HexColor("#DCE6F9"),
    )
    section_style = ParagraphStyle(
        "PGSection",
        parent=styles["Heading3"],
        fontName="Helvetica-Bold",
        fontSize=11,
        textColor=NAVY,
        spaceBefore=10,
        spaceAfter=4,
    )
    normal_small = ParagraphStyle(
        "PGSmall",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=9,
        textColor=NAVY,
        leading=13,
    )
    muted_small = ParagraphStyle(
        "PGMuted",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=8,
        textColor=MUTED,
        leading=11,
    )

    breakdown = json.loads(bill_row["breakdown_json"])
    elements = []

    # Header banner
    status_text = bill_row["status"].upper()
    header_data = [
        [
            Paragraph("PowerGrid", title_style),
            Paragraph(
                f"<b>ELECTRICITY BILL</b><br/>"
                f"Bill No: {bill_row['bill_number']}<br/>"
                f"Status: {status_text}",
                ParagraphStyle(
                    "RightHdr",
                    parent=subtitle_style,
                    alignment=2,
                    fontSize=9,
                    leading=13,
                ),
            ),
        ],
        [
            Paragraph("Smart Electricity Management System", subtitle_style),
            Paragraph(
                f"Billing Period: {bill_row['billing_period']}",
                ParagraphStyle("RightSub", parent=subtitle_style, alignment=2),
            ),
        ],
    ]
    header_tbl = Table(header_data, colWidths=[100 * mm, 78 * mm])
    header_tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), NAVY),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("LEFTPADDING", (0, 0), (-1, -1), 12),
                ("RIGHTPADDING", (0, 0), (-1, -1), 12),
                ("TOPPADDING", (0, 0), (-1, 0), 10),
                ("BOTTOMPADDING", (0, -1), (-1, -1), 10),
            ]
        )
    )
    elements.append(header_tbl)
    elements.append(Spacer(1, 8))

    # Consumer & connection details
    info_data = [
        [
            Paragraph(
                f"<b>Consumer Details</b><br/>"
                f"{bill_row['consumer_name']}<br/>"
                f"Code: {bill_row['consumer_code']}<br/>"
                f"{bill_row['consumer_address']}<br/>"
                f"{bill_row['consumer_city']}, {bill_row['consumer_state']} {bill_row['consumer_postal_code']}<br/>"
                f"Email: {bill_row['consumer_email']}<br/>"
                f"Phone: {bill_row['consumer_phone'] or 'N/A'}",
                normal_small,
            ),
            Paragraph(
                f"<b>Connection & Meter Details</b><br/>"
                f"Connection No: {bill_row['connection_number']}<br/>"
                f"Meter No: {bill_row['meter_number'] or 'N/A'} ({(bill_row['meter_type'] or '').title()})<br/>"
                f"Category: {bill_row['connection_type'].title()}<br/>"
                f"Sanctioned Load: {bill_row['sanctioned_load_kw']} kW<br/>"
                f"Tariff Plan: {bill_row['tariff_name']}<br/>"
                f"Service Area: {bill_row['service_area']}",
                normal_small,
            ),
        ]
    ]
    info_tbl = Table(info_data, colWidths=[89 * mm, 89 * mm])
    info_tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), LIGHT_BG),
                ("BOX", (0, 0), (-1, -1), 0.75, BORDER),
                ("INNERGRID", (0, 0), (-1, -1), 0.5, BORDER),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 10),
                ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                ("TOPPADDING", (0, 0), (-1, -1), 8),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
            ]
        )
    )
    elements.append(info_tbl)
    elements.append(Spacer(1, 8))

    # Dates & Reading summary
    summary_data = [
        ["Issue Date", "Due Date", "Previous Reading", "Current Reading", "Units Consumed"],
        [
            bill_row["issue_date"],
            bill_row["due_date"],
            f"{bill_row['previous_reading']:.2f}",
            f"{bill_row['current_reading']:.2f}",
            f"{bill_row['units_consumed']:.2f} kWh",
        ],
    ]
    summary_tbl = Table(summary_data, colWidths=[33 * mm, 33 * mm, 36 * mm, 36 * mm, 40 * mm])
    summary_tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), ELECTRIC),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 9),
                ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ("BOX", (0, 0), (-1, -1), 0.75, BORDER),
                ("INNERGRID", (0, 0), (-1, -1), 0.5, BORDER),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                ("FONTNAME", (4, 1), (4, 1), "Helvetica-Bold"),
            ]
        )
    )
    elements.append(summary_tbl)

    # Tariff Slab Breakdown
    elements.append(Paragraph("Tariff Slab Calculation Breakdown", section_style))
    slab_rows = [["Slab Range", "Units (kWh)", f"Rate ({currency_prefix}/kWh)", f"Amount ({currency_prefix})"]]
    for s in breakdown.get("slabs", []):
        slab_rows.append(
            [
                s["label"],
                f"{s['units']:.2f}",
                f"{s['rate']:.2f}",
                f"{s['amount']:.2f}",
            ]
        )
    if len(slab_rows) == 1:
        slab_rows.append(["No consumption recorded", "0.00", "0.00", "0.00"])

    slab_tbl = Table(slab_rows, colWidths=[70 * mm, 35 * mm, 38 * mm, 35 * mm])
    slab_tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), LIGHT_BG),
                ("TEXTCOLOR", (0, 0), (-1, 0), NAVY),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 9),
                ("ALIGN", (1, 0), (-1, -1), "RIGHT"),
                ("BOX", (0, 0), (-1, -1), 0.75, BORDER),
                ("INNERGRID", (0, 0), (-1, -1), 0.5, BORDER),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    elements.append(slab_tbl)

    # Charge Summary
    elements.append(Paragraph("Total Charges Summary", section_style))
    balance_due = max(0.0, float(bill_row["total_amount"]) - float(bill_row["amount_paid"]))
    add_label = breakdown.get("additional_charge_label", "Additional Charges")
    tax_pct = breakdown.get("tax_percent", 0)
    charges = [
        ["Description", f"Amount ({currency_prefix})"],
        ["Energy Charges (Slab Total)", f"{bill_row['energy_charge']:.2f}"],
        ["Fixed Charges", f"{bill_row['fixed_charge']:.2f}"],
        [add_label, f"{bill_row['additional_charge']:.2f}"],
        [f"Electricity Tax / Duty ({tax_pct:.2f}%)", f"{bill_row['tax_amount']:.2f}"],
        ["Late Payment Fee", f"{bill_row['late_fee']:.2f}"],
        ["Total Payable Amount", f"{bill_row['total_amount']:.2f}"],
        ["Amount Paid", f"{bill_row['amount_paid']:.2f}"],
        ["Balance Remaining", f"{balance_due:.2f}"],
    ]
    charge_tbl = Table(charges, colWidths=[128 * mm, 50 * mm])
    charge_tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), NAVY),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 9),
                ("ALIGN", (1, 0), (1, -1), "RIGHT"),
                ("BOX", (0, 0), (-1, -1), 0.75, BORDER),
                ("INNERGRID", (0, 0), (-1, -1), 0.5, BORDER),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                ("BACKGROUND", (0, 6), (-1, 6), LIGHT_BG),
                ("FONTNAME", (0, 6), (-1, 6), "Helvetica-Bold"),
                ("FONTNAME", (0, 8), (-1, 8), "Helvetica-Bold"),
                ("TEXTCOLOR", (1, 8), (1, 8), SUCCESS if balance_due == 0 else DANGER),
            ]
        )
    )
    elements.append(charge_tbl)

    # Payment history table
    if payments:
        elements.append(Paragraph("Payment History", section_style))
        pay_rows = [["Receipt No", "Date", "Method", "Status", f"Amount ({currency_prefix})"]]
        for p in payments:
            pay_rows.append(
                [
                    p["receipt_number"],
                    str(p["payment_date"])[:16],
                    p["payment_method"].replace("_", " ").title(),
                    p["status"],
                    f"{p['amount']:.2f}",
                ]
            )
        pay_tbl = Table(pay_rows, colWidths=[45 * mm, 35 * mm, 42 * mm, 26 * mm, 30 * mm])
        pay_tbl.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), LIGHT_BG),
                    ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                    ("FONTSIZE", (0, 0), (-1, -1), 8.5),
                    ("ALIGN", (4, 0), (4, -1), "RIGHT"),
                    ("BOX", (0, 0), (-1, -1), 0.75, BORDER),
                    ("INNERGRID", (0, 0), (-1, -1), 0.5, BORDER),
                    ("TOPPADDING", (0, 0), (-1, -1), 4),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ]
            )
        )
        elements.append(pay_tbl)

    elements.append(Spacer(1, 12))
    elements.append(
        Paragraph(
            "This is a computer-generated electricity bill issued by PowerGrid Smart Electricity Management System. "
            "Simulated payments are for demonstration only and do not process real financial transactions.",
            muted_small,
        )
    )

    doc.build(elements)
    buffer.seek(0)
    return buffer
