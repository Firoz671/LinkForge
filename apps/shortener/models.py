"""Models for the LinkForge URL shortener."""

from django.conf import settings
from django.core.validators import RegexValidator
from django.db import IntegrityError, models, transaction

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
