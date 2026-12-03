"""Make a renewal code from the command line (same as App Settings > Subscription > Make a renewal code).

    python manage.py make_renewal_code K7QMA-2XF4R 09/12/2029

The first value is the client's Installation ID (shown in their App Settings > Subscription), the
second the new expiry date (day/month/year). RENEWAL_SECRET in .env must match the client's.
"""

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from core.renewal_codes import CodeError, clean_install_id, make_code, parse_input_date


class Command(BaseCommand):
    help = "Make a renewal code for a client's installation."

    def add_arguments(self, parser):
        parser.add_argument("install_id", help="the client's Installation ID, e.g. K7QMA-2XF4R")
        parser.add_argument("date", help="new expiry date, DD/MM/YYYY")

    def handle(self, *args, **options):
        install_id = clean_install_id(options["install_id"])
        if not install_id:
            raise CommandError("That is not an Installation ID (10 letters and digits, like K7QMA-2XF4R).")
        expires = parse_input_date(options["date"])
        if expires is None:
            raise CommandError("Give the date as DD/MM/YYYY, for example 09/12/2029.")
        try:
            code = make_code(install_id, expires, timezone.localdate())
        except CodeError as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(f"Installation ID : {install_id}\nNew expiry date : {expires:%d/%m/%Y}\n")
        self.stdout.write(self.style.SUCCESS(f"Renewal code    : {code}"))
