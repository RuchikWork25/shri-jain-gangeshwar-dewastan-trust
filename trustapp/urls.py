from django.urls import path
from . import views

urlpatterns = [
    path("", views.home, name="home"),
    path("sevas/", views.sevas_view, name="sevas"),
    path("about/", views.about_view, name="about"),
    path("gallery/", views.gallery_view, name="gallery"),
    path("donate/", views.donate_view, name="donate"),
    path(
        "donate/create-order/",
        views.create_donation_order,
        name="create_donation_order",
    ),
    path(
        "donate/verify-payment/",
        views.verify_donation_payment,
        name="verify_donation_payment",
    ),
    path(
        "payments/razorpay/webhook/",
        views.razorpay_webhook,
        name="razorpay_webhook",
    ),
    path("management/", views.management_dashboard, name="management"),
]
