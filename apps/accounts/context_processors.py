"""Template context for pending guest link claims."""

from .claims import get_pending_guest_claim


def pending_guest_claim(request):
    """Expose a safe pending-claim count for the shared navigation banner."""
    pending = get_pending_guest_claim(request)
    return {
        "pending_guest_claim_count": pending.link_count if pending is not None else 0,
    }
