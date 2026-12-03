"""
Subscription: the expiry date of this installation, the cool-off period and the lock that follows
(the same method as the Press Management System).

    none     no expiry date is set: nothing ever locks
    active   today is on or before the expiry date
    grace    the date has passed: SUBSCRIPTION_GRACE_DAYS days (15) of daily warnings, nothing is blocked
    locked   the cool-off is over: pages, reports, lists, exports and printing still open, but nothing
             can be saved until the subscription is renewed (core.middleware.AccessMiddleware).
             The master login is never locked.

Renewal: the master login makes a renewal code from the new date and the client's Installation ID
(App Settings > Subscription, or `python manage.py make_renewal_code`); the client's administrator
pastes the code and the date is updated (core/renewal_codes.py). The master login can also set the
date by hand. Every change is kept in the history (SubscriptionLog).
"""

import datetime as dt
import os
import re
import sys

from django.conf import settings
from django.db import connections
from django.utils import timezone


def grace_days():
    return int(getattr(settings, "SUBSCRIPTION_GRACE_DAYS", 15))


def fmt(d):
    return d.strftime("%d/%m/%Y") if d else ""


def in_words(d):
    """9 December 2029 (written out, so day and month can't be mixed up)."""
    return f"{d.day} {d.strftime('%B %Y')}" if d else ""


def state(app=None, today=None):
    """Where the subscription stands today (a plain dict: used by pages, the banner and the pop-up)."""
    from . import appsettings

    app = app or appsettings.current()
    today = today or timezone.localdate()
    exp = app.sub_valid_until
    info = {
        "status": "active",
        "expires_on": exp.isoformat() if exp else None,
        "expires_display": fmt(exp),
        "days_left": None,
        "grace_days": grace_days(),
        "grace_days_left": None,
        "lock_on": None,
        "lock_display": "",
        "install_id": app.install_id,
    }
    if exp is None:
        info["status"] = "none"
        return info
    lock_on = exp + dt.timedelta(days=grace_days() + 1)  # the first locked day
    info["lock_on"], info["lock_display"] = lock_on.isoformat(), fmt(lock_on)
    if today <= exp:
        info["days_left"] = (exp - today).days
    elif today < lock_on:
        info["status"] = "grace"
        info["grace_days_left"] = (lock_on - today).days
    else:
        info["status"] = "locked"
    return info


def set_expiry(new_date, source, username="", code="", note=""):
    """Save a new expiry date (None = no expiry) and log the change. Returns the new state."""
    from . import appsettings
    from .models import AppSettings, SubscriptionLog

    app = AppSettings.load()
    old = app.sub_valid_until
    AppSettings.objects.filter(pk=app.pk).update(sub_valid_until=new_date, updated_at=timezone.now())
    app.sub_valid_until = new_date
    SubscriptionLog.objects.create(
        source=source, username=username or "", old_date=old, new_date=new_date, code=code, note=(note or "")[:255]
    )
    appsettings.forget()
    return state(app)


# ---------------------------------------------------------------------------- the first date (.env)
FORMATS = ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%d.%m.%Y")


def parse_date(value):
    """SUBSCRIPTION_EXPIRES in .env: 2027-12-31, 31-12-2027 or 31/12/2027 (None if it isn't a date)."""
    text = str(value or "").strip()
    if not re.fullmatch(r"[0-9./-]{8,10}", text):
        return None
    for f in FORMATS:
        try:
            result = dt.datetime.strptime(text, f).date()
        except ValueError:
            continue
        return result if 2000 <= result.year <= 2179 else None
    return None


def ensure_initial(sender, verbosity=1, using="default", **kwargs):
    """After `python manage.py migrate`: the first expiry date comes from SUBSCRIPTION_EXPIRES in .env
    (read once, while the history is still empty). Left empty: no expiry until the master sets a date."""
    from .models import AppSettings, SubscriptionLog

    if using != "default":
        return
    tables = connections[using].introspection.table_names()
    if SubscriptionLog._meta.db_table not in tables or AppSettings._meta.db_table not in tables:
        return  # going back with `migrate core 0006`: the table isn't there
    if SubscriptionLog.objects.using(using).exists():
        return
    app = AppSettings.objects.using(using).get_or_create(pk=1)[0]
    if app.sub_valid_until:  # a date set before renewal codes came in
        SubscriptionLog.objects.using(using).create(
            source="install", new_date=app.sub_valid_until, note="Expiry date from before renewal codes"
        )
        return
    raw = (os.environ.get("SUBSCRIPTION_EXPIRES") or "").strip()
    expires = parse_date(raw) if raw else None
    if raw and expires is None:
        sys.stderr.write(
            f"\nSUBSCRIPTION_EXPIRES='{raw}' in .env is not a date (use YYYY-MM-DD). "
            "No expiry date was set; the master login can set it in App Settings > Subscription.\n\n"
        )
    if expires:
        AppSettings.objects.using(using).filter(pk=app.pk).update(sub_valid_until=expires)
    SubscriptionLog.objects.using(using).create(
        source="install",
        new_date=expires,
        note="From SUBSCRIPTION_EXPIRES in .env" if expires else "No SUBSCRIPTION_EXPIRES in .env: no expiry",
    )
    if verbosity and expires:
        sys.stdout.write(f"\nSubscription expiry date set to {fmt(expires)} (from the .env file).\n\n")
