from django.core.management.base import BaseCommand

from estate.notifications import check


class Command(BaseCommand):
    help = "Check the scheduled notifications once and send the ones that are due (for cron / launchd)."

    def handle(self, *args, **options):
        sent = check()
        self.stdout.write(f"{sent} notification(s) sent.")
