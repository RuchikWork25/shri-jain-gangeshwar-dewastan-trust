import datetime

from django.conf import settings
from django.db import models


class Seva(models.Model):
    name = models.CharField(max_length=100)
    description = models.TextField()
    price = models.DecimalField(max_digits=8, decimal_places=2)
    timing = models.CharField(max_length=100)

    def __str__(self):
        return self.name


class Announcement(models.Model):
    title = models.CharField(max_length=200)
    content = models.TextField()
    date_posted = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.title


class Gallery(models.Model):
    title = models.CharField(max_length=100)
    image_url = models.URLField(help_text="Link to temple image")
    description = models.CharField(max_length=250, blank=True)

    def __str__(self):
        return self.title


class Donation(models.Model):
    PURPOSE_CHOICES = [
        ("General Fund", "General Temple Fund"),
        ("Annakshetra", "Annakshetra (Prasad / Meals)"),
        ("Temple Renovation", "Temple Maintenance & Renovation"),
        ("Festival Fund", "Utsav & Festival Fund"),
    ]
    PAYMENT_STATUS_CHOICES = [
        ("pending", "Pending"),
        ("paid", "Paid"),
    ]

    receipt_number = models.CharField(max_length=30, unique=True, blank=True)
    donor_name = models.CharField(max_length=150)
    phone = models.CharField(max_length=15)
    email = models.EmailField(blank=True)
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    purpose = models.CharField(
        max_length=50, choices=PURPOSE_CHOICES, default="General Fund"
    )
    transaction_id = models.CharField(
        max_length=100, blank=True, help_text="Razorpay payment ID or legacy UTR"
    )
    payment_status = models.CharField(
        max_length=10, choices=PAYMENT_STATUS_CHOICES, default="pending"
    )
    razorpay_order_id = models.CharField(
        max_length=100, blank=True, null=True, unique=True
    )
    razorpay_payment_id = models.CharField(
        max_length=100, blank=True, null=True, unique=True
    )
    pan_last4 = models.CharField(max_length=4, blank=True)
    receipt_email_sent_at = models.DateTimeField(null=True, blank=True)
    donated_at = models.DateTimeField(auto_now_add=True)
    verified = models.BooleanField(
        default=False, help_text="Check after verifying in bank statement"
    )
    pannumber = models.CharField(max_length=10, blank=True)

    def save(self, *args, **kwargs):
        is_new = self.pk is None
        super().save(*args, **kwargs)

        if is_new and not self.receipt_number:
            year = self.donated_at.year if self.donated_at else datetime.date.today().year
            self.receipt_number = f"SJGDT-{year}-{self.pk:04d}"
            super().save(update_fields=["receipt_number"])

    def __str__(self):
        return f"{self.donor_name} - ₹{self.amount} ({self.purpose})"


class Expense(models.Model):
    CATEGORY_CHOICES = [
        ("Maintenance", "Temple maintenance"),
        ("Utilities", "Utilities"),
        ("Festival", "Festival"),
        ("Annakshetra", "Annakshetra"),
        ("Supplies", "Ritual supplies"),
        ("Other", "Other"),
    ]

    expense_date = models.DateField(default=datetime.date.today)
    category = models.CharField(max_length=30, choices=CATEGORY_CHOICES)
    description = models.CharField(max_length=250)
    paid_to = models.CharField(max_length=150, blank=True)
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    reference_number = models.CharField(max_length=100, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="trust_expenses",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-expense_date", "-created_at"]

    def __str__(self):
        return f"{self.get_category_display()} - ₹{self.amount}"


class TrustProfile(models.Model):
    trust_name = models.CharField(
        max_length=100, default="Shri Jain Gangeshwar Devasthan Trust"
    )
    registration_no = models.CharField(
        max_length=30,
        blank=True,
        help_text="Enter the official trust registration number.",
    )
    is_80g_enabled = models.BooleanField(
        default=False, help_text="Enable only after receiving official 80G approval."
    )
    certificate_80g_number = models.CharField(
        max_length=100, blank=True, help_text="Enter the official 80G URN."
    )
    address = models.TextField(blank=True)
    phone = models.CharField(max_length=30, blank=True)
    email = models.EmailField(blank=True)
    morning_darshan = models.CharField(max_length=100, blank=True)
    evening_darshan = models.CharField(max_length=100, blank=True)
    upi_id = models.CharField(max_length=100, blank=True)
    bank_name = models.CharField(max_length=100, blank=True)
    bank_account_name = models.CharField(max_length=100, blank=True)
    bank_account_number = models.CharField(max_length=40, blank=True)
    bank_ifsc = models.CharField(max_length=20, blank=True)
    bank_branch = models.CharField(max_length=100, blank=True)

    def __str__(self):
        return self.trust_name
