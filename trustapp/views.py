import json
import logging
from decimal import Decimal

from django.conf import settings
from django.contrib.admin.views.decorators import staff_member_required
from django.core.exceptions import ImproperlyConfigured
from django.db import transaction
from django.db.models import Sum
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST
from razorpay.errors import SignatureVerificationError

from .forms import DonationSubmissionForm
from .models import Announcement, Donation, Expense, Gallery, Seva, TrustProfile
from .payments import (
    RazorpayUnavailable,
    create_order as create_razorpay_order,
    verify_checkout_payment,
    verify_webhook_signature,
)
from .receipts import ReceiptEmailDeliveryError, send_donation_receipt

logger = logging.getLogger(__name__)


def _trust_profile():
    return TrustProfile.objects.first()


def home(request):
    announcements = Announcement.objects.order_by("-date_posted")[:3]
    return render(
        request,
        "trustapp/home.html",
        {"announcements": announcements, "trust": _trust_profile()},
    )


def sevas_view(request):
    return render(
        request,
        "trustapp/sevas.html",
        {"sevas": Seva.objects.all(), "trust": _trust_profile()},
    )


def about_view(request):
    return render(
        request, "trustapp/about.html", {"trust": _trust_profile()}
    )


def gallery_view(request):
    return render(
        request,
        "trustapp/gallery.html",
        {"photos": Gallery.objects.all(), "trust": _trust_profile()},
    )


@require_GET
def donate_view(request):
    return render(
        request,
        "trustapp/donate.html",
        {"form": DonationSubmissionForm(), "trust": _trust_profile()},
    )


@require_POST
def create_donation_order(request):
    form = DonationSubmissionForm(request.POST)
    if not form.is_valid():
        return JsonResponse(
            {"error": "Check the donor details and try again.", "fields": form.errors},
            status=400,
        )

    donation = form.save(commit=False)
    donation.pan_last4 = form.cleaned_data["pan_number"][-4:]
    donation.pannumber = ""
    donation.save()
    amount_paise = int(donation.amount * 100)

    try:
        order = create_razorpay_order(
            amount_paise=amount_paise,
            receipt_number=donation.receipt_number,
        )
    except (ImproperlyConfigured, RazorpayUnavailable):
        donation.delete()
        logger.exception("Could not create a Razorpay order.")
        return JsonResponse(
            {"error": "Online payment is temporarily unavailable. Please try later."},
            status=503,
        )

    order_id = order.get("id")
    if (
        not order_id
        or order.get("amount") != amount_paise
        or order.get("currency") != "INR"
    ):
        donation.delete()
        logger.error("Razorpay returned an incomplete or mismatched order.")
        return JsonResponse(
            {"error": "Could not start payment. Please try again later."},
            status=502,
        )

    donation.razorpay_order_id = order_id
    donation.save(update_fields=["razorpay_order_id"])
    trust = _trust_profile()
    return JsonResponse(
        {
            "key": settings.RAZORPAY_KEY_ID,
            "order_id": order_id,
            "amount": amount_paise,
            "currency": "INR",
            "name": (
                trust.trust_name
                if trust
                else "Shri Jain Gangeshwar Devasthan Trust"
            ),
            "donor_name": donation.donor_name,
            "email": donation.email,
            "phone": donation.phone,
            "description": donation.get_purpose_display(),
        },
        status=201,
    )


def _payment_matches_donation(donation, payment, payment_id):
    return (
        payment.get("id") == payment_id
        and payment.get("order_id") == donation.razorpay_order_id
        and payment.get("amount") == int(donation.amount * 100)
        and payment.get("currency") == "INR"
    )


def _payment_is_captured(payment):
    return payment.get("status") == "captured" and payment.get("captured") is True


def _record_captured_payment(donation_id, payment_id):
    with transaction.atomic():
        donation = Donation.objects.select_for_update().get(pk=donation_id)
        if donation.payment_status == "paid":
            return donation.razorpay_payment_id == payment_id
        donation.payment_status = "paid"
        donation.verified = True
        donation.razorpay_payment_id = payment_id
        donation.transaction_id = payment_id
        donation.save(
            update_fields=(
                "payment_status",
                "verified",
                "razorpay_payment_id",
                "transaction_id",
            )
        )
        return True


def _send_receipt_result(donation):
    try:
        send_donation_receipt(donation.pk)
    except (ImproperlyConfigured, ReceiptEmailDeliveryError):
        logger.exception(
            "Payment %s was captured, but receipt email delivery failed.",
            donation.razorpay_payment_id,
        )
        return False
    donation.refresh_from_db(fields=["receipt_email_sent_at"])
    return bool(donation.receipt_email_sent_at)


@require_POST
def verify_donation_payment(request):
    try:
        data = json.loads(request.body)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return JsonResponse({"error": "Invalid payment response."}, status=400)

    order_id = data.get("razorpay_order_id") if isinstance(data, dict) else None
    payment_id = data.get("razorpay_payment_id") if isinstance(data, dict) else None
    signature = data.get("razorpay_signature") if isinstance(data, dict) else None
    if not all(
        isinstance(value, str) and value
        for value in (order_id, payment_id, signature)
    ):
        return JsonResponse(
            {"error": "Payment verification details are incomplete."}, status=400
        )

    donation = get_object_or_404(Donation, razorpay_order_id=order_id)
    if donation.payment_status == "paid":
        if donation.razorpay_payment_id != payment_id:
            return JsonResponse(
                {"error": "Payment does not match this donation."}, status=400
            )
        sent = _send_receipt_result(donation)
        return JsonResponse(
            {
                "paid": True,
                "receipt_email_sent": sent,
                "message": (
                    "Payment received. The receipt was emailed."
                    if sent
                    else "Payment received. The receipt email could not be sent; contact the trust office."
                ),
            }
        )

    try:
        payment = verify_checkout_payment(
            order_id=order_id,
            payment_id=payment_id,
            signature=signature,
        )
    except SignatureVerificationError:
        return JsonResponse({"error": "Payment signature is invalid."}, status=400)
    except RazorpayUnavailable:
        logger.exception("Razorpay payment status could not be fetched.")
        return JsonResponse(
            {"error": "Payment status is not available yet. Please retry shortly."},
            status=503,
        )
    except ImproperlyConfigured:
        logger.exception("Razorpay credentials are not configured.")
        return JsonResponse(
            {"error": "Online payment is not configured."}, status=503
        )

    if not _payment_matches_donation(donation, payment, payment_id):
        return JsonResponse(
            {"error": "Payment details do not match this donation."}, status=400
        )
    if not _payment_is_captured(payment):
        if payment.get("status") == "authorized":
            return JsonResponse(
                {
                    "paid": False,
                    "message": (
                        "Payment is authorized and awaiting capture. "
                        "Do not pay again; the receipt will be emailed after confirmation."
                    ),
                },
                status=202,
            )
        return JsonResponse(
            {"error": "Razorpay has not confirmed a captured payment."}, status=409
        )

    if not _record_captured_payment(donation.pk, payment_id):
        return JsonResponse({"error": "Payment does not match this donation."}, status=409)

    sent = _send_receipt_result(donation)
    return JsonResponse(
        {
            "paid": True,
            "receipt_email_sent": sent,
            "message": (
                "Payment received. The receipt was emailed."
                if sent
                else "Payment received. The receipt email could not be sent; contact the trust office."
            ),
        }
    )


@csrf_exempt
@require_POST
def razorpay_webhook(request):
    signature = request.headers.get("X-Razorpay-Signature", "")
    if not signature:
        return HttpResponse(status=400)

    try:
        verify_webhook_signature(raw_body=request.body, signature=signature)
    except SignatureVerificationError:
        return HttpResponse(status=400)
    except ImproperlyConfigured:
        logger.exception("Razorpay webhook secret is not configured.")
        return HttpResponse(status=503)

    try:
        event = json.loads(request.body)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return HttpResponse(status=400)

    if not isinstance(event, dict) or event.get("event") != "payment.captured":
        return HttpResponse(status=200)

    payload = event.get("payload")
    payment_container = payload.get("payment") if isinstance(payload, dict) else None
    payment = (
        payment_container.get("entity")
        if isinstance(payment_container, dict)
        else None
    )
    if not isinstance(payment, dict):
        return HttpResponse(status=400)
    order_id = payment.get("order_id")
    payment_id = payment.get("id")
    if not order_id or not payment_id:
        return HttpResponse(status=400)

    donation = Donation.objects.filter(razorpay_order_id=order_id).first()
    if donation is None:
        return HttpResponse(status=200)
    if not _payment_matches_donation(
        donation, payment, payment_id
    ) or not _payment_is_captured(payment):
        logger.error("Captured webhook did not match donation order %s.", order_id)
        return HttpResponse(status=400)
    if not _record_captured_payment(donation.pk, payment_id):
        logger.error("Conflicting payment ID received for order %s.", order_id)
        return HttpResponse(status=409)

    try:
        send_donation_receipt(donation.pk)
    except (ImproperlyConfigured, ReceiptEmailDeliveryError):
        logger.exception(
            "Payment %s was captured, but receipt email delivery failed.",
            payment_id,
        )
        return HttpResponse(status=503)
    return HttpResponse(status=200)


@staff_member_required(login_url="/admin/login/")
def management_dashboard(request):
    today = timezone.localdate()
    verified_donations = Donation.objects.filter(verified=True)
    total_donations = verified_donations.aggregate(total=Sum("amount"))["total"]
    total_expenses = Expense.objects.aggregate(total=Sum("amount"))["total"]
    month_donations = verified_donations.filter(
        donated_at__year=today.year, donated_at__month=today.month
    ).aggregate(total=Sum("amount"))["total"]
    month_expenses = Expense.objects.filter(
        expense_date__year=today.year, expense_date__month=today.month
    ).aggregate(total=Sum("amount"))["total"]

    recent_records = [
        {
            "date": donation.donated_at,
            "kind": "Donation",
            "description": donation.donor_name,
            "amount": donation.amount,
            "status": "Verified" if donation.verified else "Pending",
        }
        for donation in Donation.objects.order_by("-donated_at")[:20]
    ]
    recent_records.extend(
        {
            "date": expense.expense_date,
            "kind": "Expense",
            "description": expense.description,
            "amount": expense.amount,
            "status": expense.get_category_display(),
        }
        for expense in Expense.objects.order_by("-expense_date", "-created_at")[:20]
    )
    recent_records.sort(
        key=lambda record: record["date"].isoformat(), reverse=True
    )

    return render(
        request,
        "trustapp/management.html",
        {
            "verified_donations_total": total_donations or Decimal("0.00"),
            "expenses_total": total_expenses or Decimal("0.00"),
            "recorded_balance": (total_donations or Decimal("0.00"))
            - (total_expenses or Decimal("0.00")),
            "month_donations_total": month_donations or Decimal("0.00"),
            "month_expenses_total": month_expenses or Decimal("0.00"),
            "pending_donations": Donation.objects.filter(verified=False).count(),
            "recent_records": recent_records[:20],
        },
    )
