"""Invoice PDFs.

They are made when asked for, not stored: an invoice's details never
change.
"""

from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from .formats import format_day, format_money
from .models import Invoice

# The fonts built into PDF readers lack letters such as Ɛ, Ɔ and Ł, so
# names would print wrongly.
FONTS = Path(__file__).parent / "fonts"
pdfmetrics.registerFont(TTFont("Body", FONTS / "DejaVuSans.ttf"))
pdfmetrics.registerFont(TTFont("Bold", FONTS / "DejaVuSans-Bold.ttf"))

INK, MUTED, LINE = (
    colors.HexColor("#12302c"),
    colors.HexColor("#5b6f6a"),
    colors.HexColor("#d5dedb"),
)
BODY = ParagraphStyle(
    "body",
    fontName="Body",
    fontSize=9.5,
    leading=14,
    textColor=INK,
    splitLongWords=1,
)
SMALL = ParagraphStyle("small", parent=BODY, fontSize=8.5, textColor=MUTED)
STRONG = ParagraphStyle("strong", parent=BODY, fontName="Bold")
TITLE = ParagraphStyle("title", parent=STRONG, fontSize=18, leading=24)
RIGHT = ParagraphStyle("right", parent=BODY, alignment=TA_RIGHT)
RIGHT_SMALL = ParagraphStyle("right_small", parent=SMALL, alignment=TA_RIGHT)
RIGHT_STRONG = ParagraphStyle(
    "right_strong", parent=STRONG, alignment=TA_RIGHT
)


def _text(value, style=BODY):
    """Escape text that people typed.

    Paragraph reads tags such as <img src=...>.
    """
    return Paragraph(escape(str(value)), style)


def _status(invoice):
    if invoice.status == Invoice.Status.PAID:
        return f"Paid on {format_day(invoice.paid_at.date())}"
    return (
        "Void. No payment is needed."
        if invoice.status == Invoice.Status.VOID
        else "Waiting for payment"
    )


def invoice_pdf(invoice) -> bytes:
    facts = [
        ("Invoice number", invoice.label),
        ("Issued", format_day(invoice.issued_on)),
        ("Due", format_day(invoice.due_on)),
        ("Status", _status(invoice)),
    ]
    billed_to = [
        _text("Billed to", SMALL),
        _text(invoice.customer_name, STRONG),
        _text(invoice.customer_email),
    ]
    details = Table(
        [[_text(k, SMALL), _text(v)] for k, v in facts],
        colWidths=[32 * mm, 53 * mm],
    )
    details.setStyle(
        TableStyle(
            [
                ("TOPPADDING", (0, 0), (-1, -1), 1),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 1),
            ]
        )
    )
    rows = [
        [
            _text("Description", SMALL),
            _text("Quantity", RIGHT_SMALL),
            _text("Price", RIGHT_SMALL),
            _text("Amount", RIGHT_SMALL),
        ]
    ]
    for line in invoice.lines.all():
        price = format_money(line.unit_amount_minor, invoice.currency)
        amount = format_money(line.amount_minor, invoice.currency)
        rows.append(
            [
                _text(line.description),
                _text(line.quantity, RIGHT),
                _text(price, RIGHT),
                _text(amount, RIGHT),
            ]
        )
    total = format_money(invoice.total_minor, invoice.currency)
    rows.append([_text("Total", STRONG), "", "", _text(total, RIGHT_STRONG)])
    lines = Table(
        rows, colWidths=[78 * mm, 22 * mm, 35 * mm, 35 * mm], repeatRows=1
    )
    lines.setStyle(
        TableStyle(
            [
                ("LINEBELOW", (0, 0), (-1, -2), 0.6, LINE),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (0, -1), 0),
                ("RIGHTPADDING", (-1, 0), (-1, -1), 0),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    top = Table([[billed_to, details]], colWidths=[85 * mm, 85 * mm])
    top.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (0, -1), 0),
            ]
        )
    )

    file = BytesIO()
    document = SimpleDocTemplate(
        file,
        pagesize=A4,
        title=f"Invoice {invoice.label}",
        author=invoice.workspace.name,
        leftMargin=20 * mm,
        rightMargin=20 * mm,
        topMargin=20 * mm,
        bottomMargin=20 * mm,
        invariant=1,  # The same invoice always gives the same file.
    )
    # In a table of its own, the title lines up with the tables below
    # it.
    title = Table(
        [[_text(invoice.workspace.name, TITLE)]], colWidths=[170 * mm]
    )
    title.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0)]))
    document.build([title, Spacer(1, 10 * mm), top, Spacer(1, 10 * mm), lines])
    return file.getvalue()
