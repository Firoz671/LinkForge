"""Models for the LinkForge URL shortener."""

from django.conf import settings
from django.core.validators import RegexValidator
from django.db import IntegrityError, models, transaction
from django.db.models import F

from .codes import (
    MAX_CODE_GENERATION_ATTEMPTS,
    SHORT_CODE_LENGTH,
    SHORT_CODE_PATTERN,
    ShortCodeGenerationError,
    generate_short_code,
)
from .validators import validate_destination_url

short_code_validator = RegexValidator(
    regex=rf"^{SHORT_CODE_PATTERN}$",
    message="Short codes must be 7 letters or digits.",
)


class ShortURLManager(models.Manager):
    """Create short URLs with unique, randomly generated short codes."""

    def create_short_url(self, *, owner, destination_url):
        """Create a ShortURL, retrying code collisions up to the limit.

        IntegrityError is caught outside the atomic block so a failed insert
        always releases its savepoint before the next attempt.
        """
        last_error = None
        for _ in range(MAX_CODE_GENERATION_ATTEMPTS):
            short_code = generate_short_code()
            if self.filter(short_code=short_code).exists():
                continue
            try:
                with transaction.atomic():
                    return self.create(
                        owner=owner,
                        destination_url=destination_url,
                        short_code=short_code,
                    )
            except IntegrityError as exc:
                last_error = exc
        raise ShortCodeGenerationError(
            f"Could not generate a unique short code after {MAX_CODE_GENERATION_ATTEMPTS} attempts."
        ) from last_error


class ShortURL(models.Model):
    """A destination URL shortened to a unique case-sensitive code."""

    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="short_urls",
    )
    destination_url = models.URLField(
        max_length=2048,
        validators=[validate_destination_url],
    )
    short_code = models.CharField(
        max_length=SHORT_CODE_LENGTH,
        unique=True,
        validators=[short_code_validator],
    )
    click_count = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = ShortURLManager()

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(
                fields=["owner", "-created_at"],
                name="shorturl_owner_created_idx",
            )
        ]

    def __str__(self):
        return f"{self.short_code} -> {self.destination_url}"

    def record_click(self):
        """Atomically record a click and increment the stored click count."""
        with transaction.atomic():
            Click.objects.create(short_url=self)
            type(self).objects.filter(pk=self.pk).update(click_count=F("click_count") + 1)


class Click(models.Model):
    """A single successful visit to a short link."""

    short_url = models.ForeignKey(
        ShortURL,
        on_delete=models.CASCADE,
        related_name="clicks",
    )
    clicked_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-clicked_at"]
        indexes = [
            models.Index(
                fields=["short_url", "-clicked_at"],
                name="click_shorturl_clicked_idx",
            )
        ]

    def __str__(self):
        return f"Click on {self.short_url.short_code} at {self.clicked_at}"
