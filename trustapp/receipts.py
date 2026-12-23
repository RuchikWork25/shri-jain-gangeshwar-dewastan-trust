import smtplib
from html import escape
from io import BytesIO

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.core.mail import EmailMessage
from django.db import transaction
from django.utils import timezone
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from .models import TrustProfile


class ReceiptEmailDeliveryError(Exception):
    pass


def build_receipt_pdf(donation):
    profile = TrustProfile.objects.first()
    buffer = BytesIO()
    document = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        rightMargin=22 * mm,
        leftMargin=22 * mm,
        topMargin=24 * mm,
        bottomMargin=20 * mm,
        title=f"Donation receipt {donation.receipt_number}",
    )
    styles = getSampleStyleSheet()
    styles.add(
        ParagraphStyle(
            name="TrustHeading",
            parent=styles["Heading1"],
            alignment=TA_CENTER,
            textColor=colors.HexColor("#174b3a"),
        )
    )
    story = [
        Paragraph(
            escape(profile.trust_name if profile else "Shri Jain Gangeshwar Devasthan Trust"),
            styles["TrustHeading"],
        ),
        Paragraph("Donation Receipt", styles["Heading2"]),
        Spacer(1, 8 * mm),
    ]

    date_text = timezone.localtime(donation.donated_at).strftime(
        "%d %b %Y, %I:%M %p"
    )
    pan_text = f"XXXXXX{donation.pan_last4}" if donation.pan_last4 else "Not provided"
    rows = [
        ["Receipt number", donation.receipt_number],
        ["Date", date_text],
        ["Donor", donation.donor_name],
        ["Email", donation.email],
        ["Mobile", donation.phone],
        ["PAN (masked)", pan_text],
        ["Purpose", donation.get_purpose_display()],
        ["Amount received", f"INR {donation.amount:.2f}"],
        ["Payment reference", donation.razorpay_payment_id or donation.transaction_id],
    ]
    safe_rows = [
        [
            Paragraph(f"<b>{escape(str(label))}</b>", styles["BodyText"]),
            Paragraph(escape(str(value)), styles["BodyText"]),
        ]
        for label, value in rows
    ]
    table = Table(safe_rows, colWidths=[48 * mm, 105 * mm], hAlign="LEFT")
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#f2f5f2")),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#d8ded8")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
                ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                ("TOPPADDING", (0, 0), (-1, -1), 7),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
            ]
        )
    )
    story.extend(
        [
            table,
            Spacer(1, 10 * mm),
            Paragraph(
                "This receipt confirms that the payment was received. "
                "It is not, by itself, a certificate of eligibility for a tax deduction.",
                styles["BodyText"],
            ),
        ]
    )
    document.build(story)
    return buffer.getvalue()


@transaction.atomic
def send_donation_receipt(donation_id):
    from .models import Donation

    donation = Donation.objects.select_for_update().get(pk=donation_id)
    if donation.payment_status != "paid":
        raise ReceiptEmailDeliveryError(
            "A receipt can only be sent for a completed payment."
        )
    if donation.receipt_email_sent_at:
        return False
    if not donation.email:
        raise ReceiptEmailDeliveryError("The donor has no receipt email address.")
    if not settings.EMAIL_HOST or not settings.DEFAULT_FROM_EMAIL:
        raise ImproperlyConfigured(
            "Configure EMAIL_HOST and DEFAULT_FROM_EMAIL before sending receipts."
        )

    email = EmailMessage(
        subject=f"Donation receipt {donation.receipt_number}",
        body=(
            f"Dear {donation.donor_name},\n\n"
            "Thank you for your donation. Your payment receipt is attached as a PDF.\n"
            "The receipt confirms payment and is not, by itself, an 80G tax certificate.\n\n"
            "Shri Jain Gangeshwar Devasthan Trust"
        ),
        from_email=settings.DEFAULT_FROM_EMAIL,
        to=[donation.email],
    )
    email.attach(
        f"Donation-Receipt-{donation.receipt_number}.pdf",
        build_receipt_pdf(donation),
        "application/pdf",
    )
    try:
        sent_count = email.send(fail_silently=False)
    except (smtplib.SMTPException, OSError) as exc:
        raise ReceiptEmailDeliveryError(
            "Payment was received, but the receipt email could not be delivered."
        ) from exc
    if sent_count != 1:
        raise ReceiptEmailDeliveryError(
            "Payment was received, but the receipt email was not accepted for delivery."
        )

    donation.receipt_email_sent_at = timezone.now()
    donation.pan_last4 = ""
    donation.save(update_fields=["receipt_email_sent_at", "pan_last4"])
    return True
