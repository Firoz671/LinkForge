"""Forms for the LinkForge URL shortener."""

from django import forms

from .models import ShortURL
from .validators import MAX_DESTINATION_URL_LENGTH, validate_destination_url


class BootstrapFormMixin:
    """Add Bootstrap validation state to widgets whose fields have errors."""

    def full_clean(self):
        super().full_clean()
        for name in self.errors:
            field = self.fields.get(name)
            if field is None:
                continue
            widget = field.widget
            classes = widget.attrs.get("class", "").split()
            if "is-invalid" not in classes:
                classes.append("is-invalid")
            widget.attrs["class"] = " ".join(classes)
            widget.attrs["aria-invalid"] = "true"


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
