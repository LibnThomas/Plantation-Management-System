"""Make the monthly / yearly database backup if it is due (for cron or launchd).

    python manage.py run_backups          # only what is due (this month's / this year's backup)
    python manage.py run_backups --now    # also make one right away (in the "manual" folder)

The app does the same check by itself every 15 minutes while it is running; this command is for
computers where the app isn't always running at the start of a month.
"""

from django.core.management.base import BaseCommand, CommandError

from core.backups import BackupError, backup_dir, make_backup, run_due_backups


class Command(BaseCommand):
    help = "Make the monthly / yearly database backup if it is due."

    def add_arguments(self, parser):
        parser.add_argument("--now", action="store_true", help="Also make a backup right away.")

    def handle(self, *args, **options):
        made = run_due_backups()
        if options["now"]:
            try:
                made.append(make_backup("manual"))
            except BackupError as exc:
                raise CommandError(str(exc)) from exc
        folder = backup_dir()
        if not made:
            self.stdout.write(f"Nothing due. Backups are in {folder}")
        for item in made:
            line = f"Saved {folder / item['file']}"
            if item.get("warning"):
                line += f"  ({item['warning']})"
            self.stdout.write(self.style.SUCCESS(line))
