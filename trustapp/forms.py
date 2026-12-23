import re
from decimal import Decimal

from django import forms

from .models import Donation


class DonationSubmissionForm(forms.ModelForm):
    email = forms.EmailField(required=True)
    pan_number = forms.CharField(
        required=True,
        min_length=10,
        max_length=10,
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "autocomplete": "off",
                "autocapitalize": "characters",
            }
        ),
    )
    amount = forms.DecimalField(
        max_digits=10,
        decimal_places=2,
        min_value=Decimal("1.00"),
        widget=forms.NumberInput(
            attrs={"class": "form-control", "min": "1.00", "step": "0.01"}
        ),
    )

    class Meta:
        model = Donation
        fields = ("donor_name", "phone", "email", "amount", "purpose")
        widgets = {
            "donor_name": forms.TextInput(
                attrs={"class": "form-control", "autocomplete": "name"}
            ),
            "phone": forms.TextInput(
                attrs={"class": "form-control", "autocomplete": "tel"}
            ),
            "email": forms.EmailInput(
                attrs={"class": "form-control", "autocomplete": "email"}
            ),
            "purpose": forms.Select(attrs={"class": "form-select"}),
        }

    def clean_pan_number(self):
        pan_number = self.cleaned_data["pan_number"].strip().upper()
        if not re.fullmatch(r"[A-Z]{5}[0-9]{4}[A-Z]", pan_number):
            raise forms.ValidationError("Enter a valid 10-character PAN number.")
        return pan_number
