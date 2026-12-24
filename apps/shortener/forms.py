"""Forms for the LinkForge URL shortener."""

from django import forms

from apps.forms import BootstrapFormMixin

from .models import ShortURL
from .validators import (
    MAX_DESTINATION_URL_LENGTH,
    validate_destination_url,
    validate_public_destination_url,
)


class ShortURLForm(BootstrapFormMixin, forms.ModelForm):
    """Validate and submit a destination URL to shorten."""

    destination_url = forms.CharField(
        label="Destination URL",
        max_length=MAX_DESTINATION_URL_LENGTH,
        strip=True,
        validators=[validate_destination_url],
        help_text=(
            "Use a full http:// or https:// address. LinkForge validates the URL "
            "without visiting it."
        ),
        error_messages={
            "required": "Enter a destination URL to shorten.",
            "max_length": (
                f"Destination URLs must be {MAX_DESTINATION_URL_LENGTH} characters or fewer."
            ),
        },
        widget=forms.URLInput(
            attrs={
                "class": "form-control",
                "placeholder": "https://example.com/your-long-link",
                "autocomplete": "url",
                "inputmode": "url",
                "spellcheck": "false",
            }
        ),
    )

    class Meta:
        model = ShortURL
        fields = ("destination_url",)


class GuestShortURLForm(ShortURLForm):
    """Validate a guest destination, which must be publicly routable."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        destination_field = self.fields["destination_url"]
        destination_field.validators = [validate_public_destination_url]
        destination_field.help_text = (
            "Use a full http:// or https:// public address. LinkForge validates "
            "the URL without visiting it."
        )
