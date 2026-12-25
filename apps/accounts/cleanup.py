"""Expired guest data cleanup helpers.

Guest management access expires on a sliding schedule, but live short links
must keep redirecting and their click history must remain intact. Cleanup
therefore removes expired ``GuestProfile`` rows first and only deletes the
backing shadow user when it no longer owns links. Non-empty shadow users are
kept solely to satisfy the required ``ShortURL.owner`` reference.
"""

from dataclasses import dataclass

from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone

from apps.shortener.models import ShortURL

from .guest import is_guest_shadow_user
from .models import GuestProfile, RateLimitBucket
from .throttling import delete_expired_buckets


@dataclass(frozen=True)
class GuestCleanupResult:
    """Counts removed by a guest cleanup run."""

    expired_profiles: int
    empty_shadow_users: int
    rate_limit_buckets: int


def _expired_profiles_queryset(now):
    return GuestProfile.objects.filter(expires_at__lte=now)


def cleanup_expired_guest_data(*, now=None, dry_run=False):
    """Delete expired guest management records and ended rate-limit windows.

    Expired profiles are always removed so old raw tokens can never resolve a
    guest identity again. Their shadow users are deleted only when they are
    empty internal guest placeholders with no ownership records; shadow users
    that still own short links remain so live redirects and click history are
    preserved. All mutations run in one transaction.
    """
    now = now or timezone.now()

    if dry_run:
        expired_profiles = list(_expired_profiles_queryset(now).values_list("pk", "user_id"))
        profile_ids = [profile_id for profile_id, _ in expired_profiles]
        candidate_user_ids = [user_id for _, user_id in expired_profiles]
        user_model = get_user_model()
        empty_users = 0
        for user in user_model.objects.filter(pk__in=candidate_user_ids):
            if not is_guest_shadow_user(user):
                continue
            if GuestProfile.objects.filter(user_id=user.pk).exclude(pk__in=profile_ids).exists():
                continue
            if ShortURL.objects.filter(owner_id=user.pk).exists():
                continue
            empty_users += 1
        return GuestCleanupResult(
            expired_profiles=len(profile_ids),
            empty_shadow_users=empty_users,
            rate_limit_buckets=RateLimitBucket.objects.filter(expires_at__lte=now).count(),
        )

    with transaction.atomic():
        expired_profiles = list(
            _expired_profiles_queryset(now).select_for_update().values_list("pk", "user_id")
        )
        profile_ids = [profile_id for profile_id, _ in expired_profiles]
        candidate_user_ids = [user_id for _, user_id in expired_profiles]

        profiles_deleted = 0
        if profile_ids:
            _, deleted_by_model = GuestProfile.objects.filter(pk__in=profile_ids).delete()
            profiles_deleted = deleted_by_model.get(GuestProfile._meta.label, 0)

        empty_users_deleted = 0
        if candidate_user_ids:
            user_model = get_user_model()
            for user in user_model.objects.select_for_update().filter(pk__in=candidate_user_ids):
                if not is_guest_shadow_user(user):
                    continue
                if GuestProfile.objects.filter(user_id=user.pk).exists():
                    continue
                if ShortURL.objects.filter(owner_id=user.pk).exists():
                    continue
                user.delete()
                empty_users_deleted += 1

        buckets_deleted = delete_expired_buckets(now=now)
        return GuestCleanupResult(
            expired_profiles=profiles_deleted,
            empty_shadow_users=empty_users_deleted,
            rate_limit_buckets=buckets_deleted,
        )
