"""Alias for the guest data cleanup management command."""

from .cleanup_guest_data import Command as CleanupGuestDataCommand


class Command(CleanupGuestDataCommand):
    help = CleanupGuestDataCommand.help
