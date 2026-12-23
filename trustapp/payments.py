import razorpay
import requests
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from razorpay.errors import BadRequestError, GatewayError, ServerError


class RazorpayUnavailable(Exception):
    pass


def get_client():
    if not settings.RAZORPAY_KEY_ID or not settings.RAZORPAY_KEY_SECRET:
        raise ImproperlyConfigured(
            "Configure RAZORPAY_KEY_ID and RAZORPAY_KEY_SECRET before accepting donations."
        )
    return razorpay.Client(
        auth=(settings.RAZORPAY_KEY_ID, settings.RAZORPAY_KEY_SECRET)
    )


def create_order(*, amount_paise, receipt_number):
    client = get_client()
    try:
        return client.order.create(
            data={
                "amount": amount_paise,
                "currency": "INR",
                "receipt": receipt_number,
                "partial_payment": False,
            }
        )
    except (
        BadRequestError,
        GatewayError,
        ServerError,
        requests.exceptions.RequestException,
    ) as exc:
        raise RazorpayUnavailable(
            "Razorpay could not create the payment order."
        ) from exc


def verify_checkout_payment(*, order_id, payment_id, signature):
    client = get_client()
    client.utility.verify_payment_signature(
        {
            "razorpay_order_id": order_id,
            "razorpay_payment_id": payment_id,
            "razorpay_signature": signature,
        }
    )
    try:
        return client.payment.fetch(payment_id)
    except (
        BadRequestError,
        GatewayError,
        ServerError,
        requests.exceptions.RequestException,
    ) as exc:
        raise RazorpayUnavailable(
            "Razorpay could not confirm the payment status."
        ) from exc


def verify_webhook_signature(*, raw_body, signature):
    if not settings.RAZORPAY_WEBHOOK_SECRET:
        raise ImproperlyConfigured(
            "Configure RAZORPAY_WEBHOOK_SECRET before enabling Razorpay webhooks."
        )
    client = get_client()
    client.utility.verify_webhook_signature(
        raw_body.decode("utf-8"), signature, settings.RAZORPAY_WEBHOOK_SECRET
    )
