"""
App Settings > Database: look at another PostgreSQL database and get it ready before the app switches to it.

- inspect(): can we connect, does it already hold the app's tables, how many entries / users it has
- prepare(): create / update the app's tables (migrate); a new, empty database also gets this estate's
  settings (name, theme, subscription) and labels, the master login is copied in, and so is the
  administrator who switches (when it has no administrator yet), so somebody can always log in after
  the switch. Business data is never copied or changed.
"""

from contextlib import contextmanager

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core import serializers
from django.core.management import call_command
from django.db import connections

from config import dbswitch

ALIAS = "pms_switch_target"


def inspect(cfg):
    """{"ok", "error", "has_tables", "entries", "users"} for the database in cfg."""
    out = {"ok": False, "error": "", "has_tables": False, "entries": 0, "users": 0}
    try:
        conn = dbswitch.connect(cfg)
    except Exception as exc:  # noqa: BLE001
        out["error"] = dbswitch.check(cfg)[1] or str(exc)[:300]
        return out
    out["ok"] = True
    try:
        with conn.cursor() as cur:
            cur.execute("select to_regclass('public.estate_employee'), to_regclass('public.auth_user')")
            employees, users = cur.fetchone()
            out["has_tables"] = bool(employees)
            if employees:
                counts = []
                for table in ("estate_employee", "estate_harvest", "estate_sale", "estate_fieldoperation"):
                    cur.execute(f"select count(*) from {table}")  # noqa: S608 - fixed table names
                    counts.append(cur.fetchone()[0])
                out["entries"] = sum(counts)
            if users:
                cur.execute("select count(*) from auth_user where is_active")
                out["users"] = cur.fetchone()[0]
    except Exception as exc:  # noqa: BLE001 - tables of another app, no rights ...: report, don't fail
        out["error"] = str(exc).splitlines()[0][:300]
    finally:
        conn.close()
    return out


@contextmanager
def _target(cfg):
    """A temporary Django connection to the other database."""
    full = connections.configure_settings(
        {
            "default": settings.DATABASES["default"],
            ALIAS: {"ENGINE": "django.db.backends.postgresql", **{k: v for k, v in cfg.items() if v}},
        }
    )[ALIAS]
    connections.settings[ALIAS] = full
    try:
        yield ALIAS
    finally:
        try:
            connections[ALIAS].close()
        finally:
            del connections.settings[ALIAS]
            if hasattr(connections._connections, ALIAS):
                delattr(connections._connections, ALIAS)


def prepare(cfg, admin):
    """Make the database ready for the app. Returns a list of what was done (for the message)."""
    from . import master
    from .models import AppSettings, Label

    request_user_is_master = master.is_master(admin)

    before = inspect(cfg)
    if not before["ok"]:
        raise RuntimeError(before["error"])
    done = []
    with _target(cfg) as alias:
        call_command("migrate", database=alias, interactive=False, verbosity=0)
        done.append("tables")
        User = get_user_model()
        if not before["has_tables"]:
            # a new database: this estate's settings and labels (translations, renamed fields) come along
            for model in (AppSettings, Label):
                rows = list(model.objects.using("default").all())
                if rows:
                    model.objects.using(alias).all()._raw_delete(alias)  # the fresh defaults; no activity log
                    for obj in serializers.deserialize("json", serializers.serialize("json", rows)):
                        obj.save(using=alias)
            done.append("settings")
        if master.copy_master(alias):
            done.append("master")
        admins = User.objects.using(alias).filter(is_superuser=True, is_active=True, master_account__isnull=True)
        if not request_user_is_master and not admins.exists():
            # nobody could manage it: the administrator switching comes along, same user name and password
            fields = ("username", "password", "email", "first_name", "last_name")
            User.objects.using(alias).filter(username=admin.username).delete()
            copy = User(**{f: getattr(admin, f) for f in fields}, is_staff=True, is_superuser=True, is_active=True)
            copy.save(using=alias)
            done.append("admin")
    return done
