import os

os.environ.setdefault("DJANGO_SECRET_KEY", "test-only-secret-key-not-for-deployment")

from .settings import *

EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
DEFAULT_FROM_EMAIL = "receipts@example.org"
RAZORPAY_KEY_ID = "test-key-id"
RAZORPAY_KEY_SECRET = "test-key-secret"
RAZORPAY_WEBHOOK_SECRET = "test-webhook-secret"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": ":memory:",
    }
}
