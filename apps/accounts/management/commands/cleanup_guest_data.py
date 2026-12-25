"""Remove expired guest management records and ended rate-limit windows."""

from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.accounts.cleanup import cleanup_expired_guest_data


class Command(BaseCommand):
    help = (
        "Delete expired guest profiles, empty guest shadow users, and expired rate-limit "
        "buckets without deleting live short links or click history."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Report what would be removed without changing the database.",
        )

    def handle(self, *args, **options):
        now = timezone.now()
        result = cleanup_expired_guest_data(now=now, dry_run=options["dry_run"])
        profile_word = "profile" if result.expired_profiles == 1 else "profiles"
        user_word = "user" if result.empty_shadow_users == 1 else "users"
        bucket_word = "bucket" if result.rate_limit_buckets == 1 else "buckets"
        prefix = "Would remove" if options["dry_run"] else "Removed"
        self.stdout.write(
            self.style.SUCCESS(
                f"{prefix} {result.expired_profiles} expired guest {profile_word}, "
                f"{result.empty_shadow_users} empty shadow {user_word}, and "
                f"{result.rate_limit_buckets} expired rate-limit {bucket_word}."
            )
        )
