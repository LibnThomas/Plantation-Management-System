"""
Push notifications set up by the master login (App Settings > Notifications, NotificationRule):

- "missing": no entry today by the time set (e.g. attendance not marked by 10:30);
- "season":  no entry today although there was one on the last working day - for seasonal work like
             the Daily Labour Count or harvest: in season it reminds the first day an entry is missed, and
             once entries stop (season over) it goes quiet by itself. "Season over" (a button on the
             notification, or on the rule) stops it at once, until the next entry is added;
- "due":     a due date reached (fertilizer / field work: Next due date, up to 30 days overdue);
- "new":     as soon as an entry is added.

Messages are the master's own text with live data: {today}, {count}, {entries} and the module's fields by
their label, e.g. {Date}, {Work type}, {Block / Plot}, {Total no. of workers} - taken from the entries the
notification is about (the last working day's for "season", the due ones for "due", the new ones for
"new"). Numbers that the list adds up are added up (34 workers from two counts), other values are listed.

The checks run in the background every minute while PMS runs; a scheduled notification goes at most once
a day (NotificationSent). `python manage.py run_notifications` does one check (cron / launchd).
"""

import datetime as dt
import logging
import re
import sys
import threading
import time

from django.conf import settings
from django.core import signing
from django.db import IntegrityError, close_old_connections, transaction
from django.db.models.signals import post_save
from django.urls import reverse
from django.utils import timezone

from core import appsettings, dates, push
from core.dbrouter import DEFAULT_DB, use_db
from core.i18n import module_title, ui

from . import models as m
from .registry import get as get_cfg
from .templatetags.estate_tags import num

logger = logging.getLogger(__name__)

SLUGS = (
    "attendance",
    "work-entries",
    "group-work",
    "harvests",
    "processing",
    "field-operations",
    "sales",
    "sale-receipts",
    "expenses",
    "chemical-purchases",
    "salary-payments",
    "salary-paid",
)
DUE_FIELDS = {"field-operations": "next_due_date"}
SEASON_SALT = "pms-season-over"
OVERDUE_DAYS = 30


def modules():
    """[(slug, title)] that notifications can be about."""
    return [(slug, module_title(get_cfg(slug))) for slug in SLUGS if get_cfg(slug)]


# ---------------------------------------------------------------------------- live data in the message
def _label(field):
    text = str(field.verbose_name)
    return text[:1].upper() + text[1:]


def fields(cfg):
    """[(field name, placeholder)] of a module: its date, its list's columns and its due date."""
    names = [cfg.date_field, *cfg.list_fields, DUE_FIELDS.get(cfg.slug)]
    out, seen = [], set()
    for name in names:
        if not name or name in seen:
            continue
        seen.add(name)
        out.append((name, _label(cfg.model._meta.get_field(name))))
    return out


def module_fields():
    """{slug: {"block": bool, "job_type": bool}}: which "Only this plot / work type" filters a module has."""
    out = {}
    for slug, _title in modules():
        names = {f.name for f in get_cfg(slug).model._meta.get_fields()}
        out[slug] = {"block": "block" in names, "job_type": "job_type" in names}
    return out


def placeholders(slug):
    cfg = get_cfg(slug)
    return ["today", "count", "entries", *(label for _n, label in fields(cfg))]


def _show(record, field):
    value = getattr(record, field.name)
    if field.many_to_many:
        return ", ".join(str(x) for x in value.all())
    if value is None or value == "":
        return ""
    if field.choices:
        return str(getattr(record, f"get_{field.name}_display")())
    if isinstance(value, dt.date):
        return dates.fmt(value)
    if isinstance(value, bool):
        return ui("Yes") if value else ui("No")
    return str(value)


def values(cfg, records, today):
    """The placeholders' values for these records."""
    out = {
        "today": dates.fmt(today),
        "count": str(len(records)),
        "module": module_title(cfg),
        "estate": appsettings.current().estate_name,
    }
    model = cfg.model
    for name, label in fields(cfg):
        field = model._meta.get_field(name)
        if name in cfg.sum_fields and not field.is_relation:
            out[label] = num(sum((getattr(r, name) or 0 for r in records), 0))
            continue
        seen = []
        for r in records:
            text = num(getattr(r, name)) if field.get_internal_type() == "DecimalField" else _show(r, field)
            if text and text not in seen:
                seen.append(text)
        out[label] = ", ".join(seen) or "–"
    columns = [model._meta.get_field(n) for n in cfg.list_fields[:5]]
    out["entries"] = "\n".join(" · ".join(x for x in (_show(r, f) for f in columns) if x) for r in records)
    return out


def render(text, found):
    """{Placeholder} -> its value; unknown ones stay as they are."""
    return re.sub(r"\{([^{}\n]+)\}", lambda mt: found.get(mt.group(1).strip(), mt.group(0)), text or "")


# ---------------------------------------------------------------------------- the checks
def _records(rule, cfg):
    qs = cfg.model.objects.using(DEFAULT_DB).all()
    names = {f.name for f in cfg.model._meta.get_fields()}
    if rule.block_id and "block" in names:
        qs = qs.filter(block_id=rule.block_id)
    if rule.job_type_id and "job_type" in names:
        qs = qs.filter(job_type_id=rule.job_type_id)
    return qs


def last_working_day(rule, today):
    """The last day before today that is one of the rule's days (Saturday for a Monday, if Sunday is off)."""
    days = rule.days or list(range(7))
    for back in range(1, 8):
        day = today - dt.timedelta(days=back)
        if day.weekday() in days:
            return day
    return today - dt.timedelta(days=1)


def evaluate(rule, today):
    """The records the notification is about, or None when there is nothing to tell."""
    cfg = get_cfg(rule.module)
    if cfg is None or not cfg.date_field:
        return None
    qs, date = _records(rule, cfg), cfg.date_field
    if rule.trigger == "missing":
        if qs.filter(**{date: today}).exists():
            return None
        last = qs.filter(**{f"{date}__lt": today}).order_by(f"-{date}").values_list(date, flat=True).first()
        return list(qs.filter(**{date: last})) if last else []
    if rule.trigger == "season":
        if rule.paused or qs.filter(**{date: today}).exists():
            return None
        recs = list(qs.filter(**{date: last_working_day(rule, today)}))
        return recs or None
    if rule.trigger == "due":
        due = DUE_FIELDS.get(rule.module)
        if not due:
            return None
        recs = list(
            qs.filter(**{f"{due}__range": (today - dt.timedelta(days=OVERDUE_DAYS), today)}).order_by(due, "pk")
        )
        return recs or None
    return None


def people(rule):
    from django.contrib.auth import get_user_model

    users = get_user_model().objects.using(DEFAULT_DB).filter(is_active=True)
    if rule.recipients == "master":
        return users.filter(master_account__isnull=False)
    if rule.recipients == "admins":
        return users.filter(is_superuser=True, master_account__isnull=True)
    return users.filter(pk__in=rule.users.values("pk"))


def link(rule):
    """The page a click on the notification opens."""
    if rule.trigger in ("missing", "season"):
        if rule.module == "attendance":
            return reverse("estate:attendance_bulk")
        return reverse("estate:create", args=[rule.module])
    return reverse("estate:list", args=[rule.module])


def season_token(rule):
    return signing.dumps({"rule": rule.pk}, salt=SEASON_SALT)


def rule_from_token(token):
    data = signing.loads(token, salt=SEASON_SALT, max_age=60 * 60 * 24 * 14)
    return m.NotificationRule.objects.using(DEFAULT_DB).get(pk=data["rule"])


def message(rule, records, today):
    """(title, body) with the live data filled in."""
    found = values(get_cfg(rule.module), records, today)
    return render(rule.title, found), render(rule.message, found)


def deliver(rule, records, today, key, users=None):
    """Send the notification once for this key (rule:date or rule:new:pks). Returns how many devices got it,
    or None if it was sent already."""
    title, body = message(rule, records, today)
    try:
        with transaction.atomic(using=DEFAULT_DB):
            sent = m.NotificationSent.objects.using(DEFAULT_DB).create(rule=rule, key=key[:80], text=body)
    except IntegrityError:
        return None  # another check (or PMS process) sent it already
    actions, extra = [], {}
    if rule.trigger == "season":
        actions = [{"action": "season", "title": ui("Season over")}]
        extra = {"season_url": reverse("core:notification_season", args=[season_token(rule)])}
    count = push.send(
        list(users if users is not None else people(rule)),
        title,
        body,
        link(rule),
        tag=f"pms-rule-{rule.pk}",
        actions=actions,
        extra=extra,
    )
    m.NotificationSent.objects.using(DEFAULT_DB).filter(pk=sent.pk).update(devices=count)
    return count


def check(now=None):
    """One round of the scheduled notifications. Returns how many were sent."""
    now = timezone.localtime(now)
    today, sent = now.date(), 0
    with use_db(DEFAULT_DB):
        rules = m.NotificationRule.objects.using(DEFAULT_DB).filter(enabled=True).exclude(trigger="new")
        for rule in rules:
            if today.weekday() not in rule.days or now.time() < rule.time:
                continue
            key = f"{rule.pk}:{today.isoformat()}"
            if m.NotificationSent.objects.using(DEFAULT_DB).filter(key=key).exists():
                continue
            try:
                records = evaluate(rule, today)
                if records is not None and deliver(rule, records, today, key) is not None:
                    sent += 1
            except Exception:  # one broken rule must not stop the others
                logger.exception("Notification %s failed", rule)
    return sent


# ---------------------------------------------------------------------------- new entries
_pending = threading.local()


def _saved(sender, instance, created, using=None, **kwargs):
    if using not in (None, DEFAULT_DB):  # demo data: no notifications
        return
    slug = next((s for s in SLUGS if get_cfg(s) and get_cfg(s).model is sender), None)
    if slug is None or not created:
        return
    try:
        # a new entry ends "Season over": the reminders work again
        m.NotificationRule.objects.using(DEFAULT_DB).filter(module=slug, paused=True).update(paused=False)
        if not m.NotificationRule.objects.using(DEFAULT_DB).filter(module=slug, trigger="new", enabled=True).exists():
            return
        queue = getattr(_pending, "items", None)
        first = queue is None
        if first:
            queue = _pending.items = {}
        queue.setdefault(slug, []).append(instance.pk)
        if first:  # after the whole save (e.g. a day's attendance) went through; at once outside a transaction
            transaction.on_commit(_flush, using=DEFAULT_DB)
    except Exception:
        logger.exception("Notification for a new %s failed", slug)


def _flush():
    """After the save went through: one notification per rule for everything added together (e.g. a whole
    day's attendance), sent in the background so the page doesn't wait."""
    queue = getattr(_pending, "items", None) or {}
    _pending.items = None
    if queue:
        threading.Thread(target=_send_new, args=(queue,), daemon=True).start()


def _send_new(queue):
    try:
        with use_db(DEFAULT_DB):
            today = timezone.localdate()
            for slug, pks in queue.items():
                cfg = get_cfg(slug)
                for rule in m.NotificationRule.objects.using(DEFAULT_DB).filter(
                    module=slug, trigger="new", enabled=True
                ):
                    if today.weekday() not in rule.days:
                        continue
                    records = list(_records(rule, cfg).filter(pk__in=pks).order_by("pk"))
                    if records:
                        deliver(rule, records, today, f"{rule.pk}:new:{records[0].pk}:{records[-1].pk}")
    except Exception:
        logger.exception("Notifications for new entries failed")
    finally:
        close_old_connections()


def connect():
    for slug in SLUGS:
        cfg = get_cfg(slug)
        if cfg:
            post_save.connect(_saved, sender=cfg.model, dispatch_uid=f"pms_notify_{slug}")


# ---------------------------------------------------------------------------- background checks
_started = threading.Event()
CHECK_EVERY = 60


def _loop():
    while True:
        try:
            check()
        except Exception:
            logger.exception("Notification check failed")
        finally:
            close_old_connections()
        time.sleep(CHECK_EVERY)


def serving():
    """True in the process that serves the pages (runserver's worker, gunicorn), not in other commands."""
    import os

    command = sys.argv[1] if len(sys.argv) > 1 else ""
    if command == "runserver":
        return os.environ.get("RUN_MAIN") == "true" or "--noreload" in sys.argv
    return "gunicorn" in os.path.basename(sys.argv[0] or "")


def ensure_running():
    """Start the minute-by-minute checks once in this PMS process (not in tests, commands or the phone app)."""
    if _started.is_set() or settings.MOBILE_APP or not push.available():
        return
    if "test" in sys.argv[1:2] or not getattr(settings, "NOTIFICATIONS_AUTO", True):
        return
    _started.set()
    threading.Thread(target=_loop, name="pms-notifications", daemon=True).start()
