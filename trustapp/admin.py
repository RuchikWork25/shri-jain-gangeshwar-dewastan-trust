from django.contrib import admin

from django.core.exceptions import ImproperlyConfigured

from .models import Announcement, Donation, Expense, Gallery, Seva, TrustProfile
from .receipts import ReceiptEmailDeliveryError, send_donation_receipt


@admin.register(Seva)
class SevaAdmin(admin.ModelAdmin):
    list_display = ("name", "price", "timing")
    search_fields = ("name", "description")


@admin.register(Announcement)
class AnnouncementAdmin(admin.ModelAdmin):
    list_display = ("title", "date_posted")
    search_fields = ("title", "content")
    ordering = ("-date_posted",)


@admin.register(Gallery)
class GalleryAdmin(admin.ModelAdmin):
    list_display = ("title", "image_url")
    search_fields = ("title", "description")


@admin.register(TrustProfile)
class TrustProfileAdmin(admin.ModelAdmin):
    fieldsets = (
        ("Trust information", {"fields": ("trust_name", "registration_no")}),
        (
            "Contact and darshan",
            {
                "fields": (
                    "address",
                    "phone",
                    "email",
                    "morning_darshan",
                    "evening_darshan",
                )
            },
        ),
        (
            "Donation payment details",
            {
                "fields": (
                    "upi_id",
                    "bank_name",
                    "bank_account_name",
                    "bank_account_number",
                    "bank_ifsc",
                    "bank_branch",
                )
            },
        ),
        (
            "80G details",
            {"fields": ("is_80g_enabled", "certificate_80g_number")},
        ),
    )


@admin.register(Donation)
class DonationAdmin(admin.ModelAdmin):
    list_display = (
        "receipt_number",
        "donor_name",
        "amount",
        "purpose",
        "transaction_id",
        "payment_status",
        "verified",
        "donated_at",
        "receipt_email_sent_at",
    )
    list_filter = ("payment_status", "verified", "purpose", "donated_at")
    search_fields = (
        "receipt_number",
        "donor_name",
        "transaction_id",
        "phone",
        "email",
    )
    readonly_fields = (
        "receipt_number",
        "razorpay_order_id",
        "razorpay_payment_id",
        "receipt_email_sent_at",
        "donated_at",
    )
    exclude = ("pannumber", "pan_last4")
    actions = ("resend_receipt_email",)

    @admin.action(description="Send or retry receipt email for paid donations")
    def resend_receipt_email(self, request, queryset):
        sent = 0
        failures = 0
        for donation in queryset.filter(payment_status="paid"):
            try:
                sent += bool(send_donation_receipt(donation.pk))
            except (ImproperlyConfigured, ReceiptEmailDeliveryError):
                failures += 1

        if sent:
            self.message_user(
                request, f"Sent {sent} donation receipt email(s).", messages.SUCCESS
            )
        if failures:
            self.message_user(
                request,
                f"Could not send {failures} receipt email(s). Check the email configuration.",
                messages.ERROR,
            )


@admin.register(Expense)
class ExpenseAdmin(admin.ModelAdmin):
    list_display = (
        "expense_date",
        "category",
        "description",
        "paid_to",
        "amount",
        "reference_number",
        "created_by",
    )
    list_filter = ("category", "expense_date")
    search_fields = ("description", "paid_to", "reference_number")
    date_hierarchy = "expense_date"
    readonly_fields = ("created_by", "created_at")

    def save_model(self, request, obj, form, change):
        if not obj.created_by_id:
            obj.created_by = request.user
        super().save_model(request, obj, form, change)
