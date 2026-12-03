"""
The master login: the supplier's own login on every installation (the same idea as the Press
Management System).

* Made by `python manage.py migrate` when there is none yet. User name and password come from
  MASTER_USERNAME and MASTER_PASSWORD in the .env file (nothing is written in the code); without
  MASTER_PASSWORD a strong random password is made and printed once. Change it later with
  `python manage.py master_password`.
* It is an administrator that the estate's administrators can't see or change (Admin / Users
  doesn't list it), and the subscription never locks it.
* Only the master login sets the expiry date, makes renewal codes and makes / restores database
  backups (App Settings > Subscription and > Backup & restore).
"""

import os
import secrets
import sys

from django.db import connections


def is_master(user):
    """True for the master login."""
    if not user or not getattr(user, "is_authenticated", False):
        return False
    cached = getattr(user, "_pms_is_master", None)
    if cached is None:
        from .models import MasterAccount

        cached = MasterAccount.objects.filter(user_id=user.pk).exists()
        user._pms_is_master = cached
    return cached


def master_user(using="default"):
    from django.contrib.auth import get_user_model

    return get_user_model().objects.using(using).filter(master_account__isnull=False).first()


def ensure_master_login(sender, verbosity=1, using="default", **kwargs):
    """post_migrate: create the master login if there isn't one yet (only in the app's own database;
    a database chosen in App Settings > Database gets a copy of it when it is prepared)."""
    from django.contrib.auth import get_user_model

    from .models import MasterAccount

    if using != "default":
        return
    if MasterAccount._meta.db_table not in connections[using].introspection.table_names():
        return  # going back with `migrate core 0006`: the table isn't there
    if MasterAccount.objects.using(using).exists():
        return
    User = get_user_model()
    username = (os.environ.get("MASTER_USERNAME") or "master").strip()
    password = os.environ.get("MASTER_PASSWORD") or ""
    generated = not password
    if generated:
        password = secrets.token_urlsafe(12)
    if User.objects.using(using).filter(username__iexact=username).exists():
        sys.stderr.write(
            f"\nMaster login NOT created: the user name '{username}' is already used by another login.\n"
            "Set a different MASTER_USERNAME in the .env file and run `python manage.py migrate` again.\n\n"
        )
        return
    user = User(username=username, first_name="Master", is_staff=True, is_superuser=True)
    user.set_password(password)
    user.save(using=using)
    MasterAccount.objects.using(using).create(user=user)
    if verbosity:
        if generated:
            sys.stdout.write(
                "\n================ MASTER LOGIN CREATED ================\n"
                f"  User name : {username}\n"
                f"  Password  : {password}\n"
                "  Write this password down now - it is shown only once.\n"
                "  (Set MASTER_USERNAME / MASTER_PASSWORD in .env to choose your own,\n"
                "   or change it with: python manage.py master_password)\n"
                "======================================================\n\n"
            )
        else:
            sys.stdout.write(f"\nMaster login '{username}' created from the .env file.\n\n")


def copy_master(to_alias, from_alias="default"):
    """Give another database (App Settings > Database) the same master login. Returns True if copied."""
    from .models import MasterAccount

    source = master_user(from_alias)
    if source is None or MasterAccount.objects.using(to_alias).exists():
        return False
    User = type(source)
    if User.objects.using(to_alias).filter(username__iexact=source.username).exists():
        return False  # somebody else there has this user name: never take over their login
    fields = ("username", "password", "email", "first_name", "last_name")
    user = User(**{name: getattr(source, name) for name in fields}, is_staff=True, is_superuser=True, is_active=True)
    user.save(using=to_alias)
    MasterAccount.objects.using(to_alias).create(user=user)
    return True
