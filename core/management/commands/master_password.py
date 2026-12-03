"""Change the master login's password (and, if you like, its user name).

    python manage.py master_password            # asks for the new password
    python manage.py master_password --username owner

Only someone who can run commands on the server can do this; it is not possible from the web pages.
"""

import getpass

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from core.models import MasterAccount


class Command(BaseCommand):
    help = "Change the master login's password."

    def add_arguments(self, parser):
        parser.add_argument("--username", help="Also change the master user name.")

    def handle(self, *args, **opts):
        master = MasterAccount.objects.select_related("user").first()
        if master is None:
            raise CommandError("There is no master login yet. Run `python manage.py migrate` first.")
        user = master.user
        password = getpass.getpass("New master password: ")
        if not password or password != getpass.getpass("New master password (again): "):
            raise CommandError("The passwords are empty or do not match. Nothing was changed.")
        if opts.get("username"):
            new = opts["username"].strip()
            if get_user_model().objects.filter(username__iexact=new).exclude(pk=user.pk).exists():
                raise CommandError(f"The user name '{new}' is already used by another login.")
            user.username = new
        user.set_password(password)
        user.save()
        self.stdout.write(self.style.SUCCESS(f"Master login '{user.username}' updated."))
