import hashlib
import hmac
import json
from datetime import date
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core import mail
from django.conf import settings
from django.test import TestCase
from razorpay import Client
from razorpay.errors import SignatureVerificationError

from .models import Donation, Expense
from .payments import verify_checkout_payment, verify_webhook_signature


class DonationCheckoutTests(TestCase):
    def valid_donor_details(self, **overrides):
        data = {
            "donor_name": "Test Donor",
            "phone": "9876543210",
            "email": "donor@example.com",
            "pan_number": "ABCDE1234F",
            "amount": "123.45",
            "purpose": "General Fund",
        }
        data.update(overrides)
        return data

    @patch("trustapp.views.create_razorpay_order")
    def test_creates_order_and_does_not_store_full_pan(self, create_order):
        create_order.return_value = {
            "id": "order_test_123",
            "amount": 12345,
            "currency": "INR",
        }

        response = self.client.post(
            "/donate/create-order/", self.valid_donor_details()
        )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["amount"], 12345)
        donation = Donation.objects.get()
        self.assertEqual(donation.razorpay_order_id, "order_test_123")
        self.assertEqual(donation.pan_last4, "234F")
        self.assertEqual(donation.pannumber, "")
        self.assertEqual(donation.payment_status, "pending")
        create_order.assert_called_once_with(
            amount_paise=12345, receipt_number=donation.receipt_number
        )

    @patch("trustapp.views.create_razorpay_order")
    def test_rejects_invalid_pan_without_creating_an_order(self, create_order):
        response = self.client.post(
            "/donate/create-order/",
            self.valid_donor_details(pan_number="not-a-pan"),
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(Donation.objects.count(), 0)
        create_order.assert_not_called()

    def test_captured_payment_sends_pdf_and_clears_pan_fragment(self):
        donation = self.create_donation()
        with patch(
            "trustapp.views.verify_checkout_payment",
            return_value={
                "id": "pay_test_123",
                "order_id": "order_test_123",
                "amount": 10000,
                "currency": "INR",
                "status": "captured",
                "captured": True,
            },
        ):
            response = self.client.post(
                "/donate/verify-payment/",
                data=json.dumps(
                    {
                        "razorpay_order_id": "order_test_123",
                        "razorpay_payment_id": "pay_test_123",
                        "razorpay_signature": "valid-test-signature",
                    }
                ),
                content_type="application/json",
            )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["paid"])
        self.assertTrue(response.json()["receipt_email_sent"])
        donation.refresh_from_db()
        self.assertEqual(donation.payment_status, "paid")
        self.assertTrue(donation.verified)
        self.assertEqual(donation.razorpay_payment_id, "pay_test_123")
        self.assertEqual(donation.transaction_id, "pay_test_123")
        self.assertEqual(donation.pan_last4, "")
        self.assertIsNotNone(donation.receipt_email_sent_at)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["donor@example.com"])
        filename, pdf_content, content_type = mail.outbox[0].attachments[0]
        self.assertTrue(filename.endswith(".pdf"))
        self.assertEqual(content_type, "application/pdf")
        self.assertTrue(pdf_content.startswith(b"%PDF"))
        self.assertNotIn(b"ABCDE1234F", pdf_content)

    def test_authorized_but_uncaptured_payment_is_not_counted_as_paid(self):
        donation = self.create_donation()
        with patch(
            "trustapp.views.verify_checkout_payment",
            return_value={
                "id": "pay_test_123",
                "order_id": "order_test_123",
                "amount": 10000,
                "currency": "INR",
                "status": "authorized",
                "captured": False,
            },
        ):
            response = self.client.post(
                "/donate/verify-payment/",
                data=json.dumps(
                    {
                        "razorpay_order_id": donation.razorpay_order_id,
                        "razorpay_payment_id": "pay_test_123",
                        "razorpay_signature": "valid-test-signature",
                    }
                ),
                content_type="application/json",
            )

        self.assertEqual(response.status_code, 202)
        donation.refresh_from_db()
        self.assertEqual(donation.payment_status, "pending")
        self.assertFalse(donation.verified)
        self.assertEqual(mail.outbox, [])

    def test_payment_amount_must_match_the_donation(self):
        donation = self.create_donation()
        with patch(
            "trustapp.views.verify_checkout_payment",
            return_value={
                "id": "pay_test_123",
                "order_id": "order_test_123",
                "amount": 9999,
                "currency": "INR",
                "status": "captured",
                "captured": True,
            },
        ):
            response = self.client.post(
                "/donate/verify-payment/",
                data=json.dumps(
                    {
                        "razorpay_order_id": donation.razorpay_order_id,
                        "razorpay_payment_id": "pay_test_123",
                        "razorpay_signature": "valid-test-signature",
                    }
                ),
                content_type="application/json",
            )

        self.assertEqual(response.status_code, 400)
        donation.refresh_from_db()
        self.assertEqual(donation.payment_status, "pending")
        self.assertFalse(donation.verified)

    @patch("trustapp.views.verify_webhook_signature")
    def test_captured_webhook_is_idempotent(self, verify_webhook):
        donation = self.create_donation()
        body = json.dumps(
            {
                "event": "payment.captured",
                "payload": {
                    "payment": {
                        "entity": {
                            "id": "pay_test_123",
                            "order_id": "order_test_123",
                            "amount": 10000,
                            "currency": "INR",
                            "status": "captured",
                            "captured": True,
                        }
                    }
                },
            }
        )

        for _ in range(2):
            response = self.client.post(
                "/payments/razorpay/webhook/",
                data=body,
                content_type="application/json",
                HTTP_X_RAZORPAY_SIGNATURE="valid-test-signature",
            )
            self.assertEqual(response.status_code, 200)

        donation.refresh_from_db()
        self.assertEqual(donation.payment_status, "paid")
        self.assertEqual(donation.razorpay_payment_id, "pay_test_123")
        self.assertIsNotNone(donation.receipt_email_sent_at)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(verify_webhook.call_count, 2)

    def create_donation(self):
        return Donation.objects.create(
            donor_name="Test Donor",
            phone="9876543210",
            email="donor@example.com",
            amount=Decimal("100.00"),
            purpose="General Fund",
            razorpay_order_id="order_test_123",
            pan_last4="234F",
        )


class RazorpaySignatureTests(TestCase):
    def test_valid_checkout_signature_fetches_payment(self):
        order_id = "order_test_signature"
        payment_id = "pay_test_signature"
        secret = settings.RAZORPAY_KEY_SECRET.encode()
        signature = hmac.new(
            secret,
            f"{order_id}|{payment_id}".encode(),
            hashlib.sha256,
        ).hexdigest()
        client = Client(
            auth=(settings.RAZORPAY_KEY_ID, settings.RAZORPAY_KEY_SECRET)
        )
        expected_payment = {"id": payment_id}
        with patch("trustapp.payments.razorpay.Client", return_value=client):
            with patch.object(
                client.payment, "fetch", return_value=expected_payment
            ) as fetch_payment:
                payment = verify_checkout_payment(
                    order_id=order_id,
                    payment_id=payment_id,
                    signature=signature,
                )

        self.assertEqual(payment, expected_payment)
        fetch_payment.assert_called_once_with(payment_id)

    def test_checkout_signature_is_verified_before_payment_fetch(self):
        order_id = "order_test_signature"
        payment_id = "pay_test_signature"
        client = Client(
            auth=(settings.RAZORPAY_KEY_ID, settings.RAZORPAY_KEY_SECRET)
        )
        with patch("trustapp.payments.razorpay.Client", return_value=client):
            with patch.object(client.payment, "fetch") as fetch_payment:
                with self.assertRaises(SignatureVerificationError):
                    verify_checkout_payment(
                        order_id=order_id,
                        payment_id=payment_id,
                        signature="invalid-signature",
                    )
                fetch_payment.assert_not_called()

    def test_webhook_signature_uses_exact_raw_body(self):
        body = b'{"event":"payment.captured"}'
        signature = hmac.new(
            settings.RAZORPAY_WEBHOOK_SECRET.encode(),
            body,
            hashlib.sha256,
        ).hexdigest()

        verify_webhook_signature(raw_body=body, signature=signature)
        with self.assertRaises(SignatureVerificationError):
            verify_webhook_signature(raw_body=body + b" ", signature=signature)


class PublicPagesTests(TestCase):
    def test_public_pages_render_without_trust_profile(self):
        for path in ("/", "/about/", "/sevas/", "/gallery/", "/donate/"):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 200)


class ManagementDashboardTests(TestCase):
    def setUp(self):
        self.staff = get_user_model().objects.create_user(
            username="trust-admin", password="test-password", is_staff=True
        )

    def test_dashboard_requires_staff_login(self):
        response = self.client.get("/management/")
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response["Location"].startswith("/admin/login/"))

    def test_dashboard_rejects_non_staff_users(self):
        user = get_user_model().objects.create_user(
            username="regular-user", password="test-password"
        )
        self.client.force_login(user)

        self.assertNotEqual(self.client.get("/management/").status_code, 200)

    def test_dashboard_summarizes_verified_income_and_expenses(self):
        Donation.objects.create(
            donor_name="Verified Donor",
            phone="9876543210",
            amount=Decimal("1000.00"),
            purpose="General Fund",
            transaction_id="UTR-VERIFIED",
            verified=True,
        )
        Donation.objects.create(
            donor_name="Pending Donor",
            phone="9876543211",
            amount=Decimal("500.00"),
            purpose="General Fund",
            transaction_id="UTR-PENDING",
        )
        Expense.objects.create(
            expense_date=date.today(),
            category="Maintenance",
            description="Temple repairs",
            amount=Decimal("125.00"),
        )
        self.client.force_login(self.staff)

        response = self.client.get("/management/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["verified_donations_total"], Decimal("1000.00"))
        self.assertEqual(response.context["expenses_total"], Decimal("125.00"))
        self.assertEqual(response.context["pending_donations"], 1)
