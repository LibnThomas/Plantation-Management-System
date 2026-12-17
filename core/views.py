import csv
import datetime as dt
import io
import json
import re
import tempfile

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required, user_passes_test
from django.core.management import call_command
from django.core.paginator import Paginator
from django.db import DatabaseError, transaction
from django.db.models import Q
from django.http import FileResponse, Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from . import appsettings, backups, i18n, modules, renewal_codes, subscription
from . import demo as demo_service
from .exports import csv_response
from .forms import DatabaseForm, GeneralForm, NotificationRuleForm, SecurityForm, ThemeForm
from .i18n import N_, ui
from .master import is_master
from .middleware import DEMO_SESSION_KEY, LANG_SESSION_KEY
from .models import (
    WEEKDAYS,  # noqa: E402
    ActivityLog,
    AppSettings,
    FontChoice,
    Label,
    ModuleSetting,
    PushDevice,
    SubscriptionLog,
    ThemePreset,
    UserPreference,
)

staff_required = user_passes_test(lambda u: u.is_active and u.is_staff)


def _back(request, fallback="/"):
    nxt = request.POST.get("next") or request.GET.get("next") or request.META.get("HTTP_REFERER") or fallback
    if not url_has_allowed_host_and_scheme(nxt, allowed_hosts={request.get_host()}):
        nxt = fallback
    return redirect(nxt)


@require_POST
def set_language(request):
    lang = request.POST.get("language", "en")
    if lang in i18n.LANG_CODES:
        request.session[LANG_SESSION_KEY] = lang
        if request.user.is_authenticated:
            UserPreference.objects.update_or_create(user=request.user, defaults={"language": lang})
    return _back(request)


# ---------------------------------------------------------------------------
# Labels & translations
# ---------------------------------------------------------------------------
@login_required
@staff_required
def labels(request):
    qs = Label.objects.all()
    q, group = request.GET.get("q", "").strip(), request.GET.get("group", "")
    if q:
        qs = qs.filter(
            Q(key__icontains=q)
            | Q(default__icontains=q)
            | Q(en__icontains=q)
            | Q(ml__icontains=q)
            | Q(hi__icontains=q)
            | Q(ta__icontains=q)
        )
    if group:
        qs = qs.filter(group=group)
    if request.GET.get("missing"):
        qs = qs.filter(Q(ml="") | Q(hi="") | Q(ta=""))

    if request.method == "POST":
        ids = [int(i) for i in request.POST.getlist("ids") if i.isdigit()]
        changed = []
        for lbl in Label.objects.filter(pk__in=ids):
            if request.POST.get(f"reset_{lbl.pk}"):
                lbl.en = lbl.default
                changed.append(lbl)
                continue
            dirty = False
            for code in i18n.LANG_CODES:
                value = request.POST.get(f"{code}_{lbl.pk}")
                if value is not None and value.strip() != getattr(lbl, code):
                    setattr(lbl, code, value.strip())
                    dirty = True
            if dirty:
                changed.append(lbl)
        for lbl in changed:
            if not lbl.en:
                lbl.en = lbl.default
            lbl.save()
        i18n.refresh(force=True)
        messages.success(request, ui("{n} labels saved.", n=len(changed)))
        return redirect(request.get_full_path())

    page = Paginator(qs, 40).get_page(request.GET.get("page"))
    return render(
        request,
        "core/labels.html",
        {
            "page": page,
            "q": q,
            "group": group,
            "groups": Label.objects.order_by("group").values_list("group", flat=True).distinct(),
            "languages": i18n.LANGUAGES,
        },
    )


@login_required
@staff_required
def labels_export(request):
    resp, w = csv_response(f"labels-{timezone.localdate()}.csv")
    w.writerow(["key", "group", "default", *i18n.LANG_CODES])
    w.writerows(Label.objects.values_list("key", "group", "default", *i18n.LANG_CODES).iterator(chunk_size=1000))
    return resp


@login_required
@staff_required
@require_POST
def labels_import(request):
    upload = request.FILES.get("file")
    if not upload:
        messages.error(request, ui("Choose a CSV file first."))
        return redirect("core:labels")
    try:
        rows = list(csv.DictReader(io.StringIO(upload.read().decode("utf-8-sig"))))
    except (UnicodeDecodeError, csv.Error):
        messages.error(request, ui("This file could not be read. Use a CSV exported from this page."))
        return redirect("core:labels")
    existing = {lbl.key: lbl for lbl in Label.objects.filter(key__in=[r.get("key") for r in rows])}
    changed = []
    for r in rows:
        lbl = existing.get(r.get("key"))
        if not lbl:
            continue
        dirty = False
        for code in i18n.LANG_CODES:
            if code in r and r[code] is not None and r[code].strip() != getattr(lbl, code):
                setattr(lbl, code, r[code].strip())
                dirty = True
        if dirty:
            lbl.en = lbl.en or lbl.default
            lbl.updated_at = timezone.now()
            changed.append(lbl)
    Label.objects.bulk_update(changed, [*i18n.LANG_CODES, "updated_at"], batch_size=500)
    i18n.refresh(force=True)
    messages.success(request, ui("{n} labels updated from the file.", n=len(changed)))
    return redirect("core:labels")


# ---------------------------------------------------------------------------
# Demo mode
# ---------------------------------------------------------------------------
@login_required
def demo(request):
    if request.method == "POST":
        action = request.POST.get("action")
        try:
            if action == "enable":
                generated = demo_service.enable()
                request.session[DEMO_SESSION_KEY] = True
                messages.success(request, ui("Demo mode is on. You are now looking at sample data."))
                if generated:
                    messages.info(request, ui("Sample data was created for the demo."))
                return redirect("dashboard")
            if action == "disable":
                request.session.pop(DEMO_SESSION_KEY, None)
                messages.success(request, ui("Back to your own data."))
                return redirect("dashboard")
            if action == "regenerate" and request.user.is_staff:
                demo_service.generate(reset=True)
                request.session[DEMO_SESSION_KEY] = True
                messages.success(request, ui("Fresh sample data created."))
                return redirect("dashboard")
        except DatabaseError as exc:
            messages.error(request, ui("The demo database could not be prepared: {error}", error=str(exc)[:300]))
        return redirect("core:demo")
    return render(request, "core/demo.html", {"demo_ready": demo_service.has_data()})


# ---------------------------------------------------------------------------
# Per-user text size
# ---------------------------------------------------------------------------
@login_required
@require_POST
def text_size(request):
    try:
        size = int(request.POST.get("size", 100))
    except ValueError:
        size = 100
    if 80 <= size <= 150:
        UserPreference.objects.update_or_create(user=request.user, defaults={"text_size": size})
    return _back(request)


# ---------------------------------------------------------------------------
# App Settings (administrators only)
# ---------------------------------------------------------------------------
admin_required = user_passes_test(lambda u: u.is_active and u.is_superuser)
SETTINGS_TABS = (
    "general",
    "theme",
    "subscription",
    "security",
    "database",
    "modules",
    "notifications",
    "backup",
    "activity",
)
MASTER_TABS = ("database", "modules", "notifications", "backup", "activity")  # only the master login sees these


@login_required
@admin_required
def app_settings(request):
    app = AppSettings.objects.select_related("font", "theme_preset").get(pk=request.app_settings.pk)
    master = request.is_master
    tab = request.POST.get("tab") or request.GET.get("tab") or "general"
    tab = tab if tab in SETTINGS_TABS else "general"
    if tab in MASTER_TABS and not master:  # the master login only
        if request.method == "POST":
            return redirect(request.path)
        tab = "general"
    forms_ = {
        "general": GeneralForm(instance=app),
        "theme": ThemeForm(instance=app),
        "security": SecurityForm(instance=app),
    }
    extra = {}
    if tab == "database" and settings.DB_SWITCH_ALLOWED:
        extra = _database_tab(request)
        if "redirect" in extra:
            return extra["redirect"]
    if request.method == "POST" and tab == "subscription":
        result = _subscription_post(request, master)
        if isinstance(result, HttpResponse):
            return result
        extra.update(result)
    elif request.method == "POST" and tab == "backup":
        return _backup_post(request)
    elif request.method == "POST" and tab == "modules":
        return _modules_post(request)
    elif request.method == "POST" and tab == "notifications":
        return _notifications_post(request)
    elif request.method == "POST" and tab in forms_:
        data, files = request.POST, request.FILES
        form = {
            "general": lambda: GeneralForm(data, files, instance=app),
            "theme": lambda: ThemeForm(data, instance=app),
            "security": lambda: SecurityForm(data, instance=app),
        }[tab]()
        forms_[tab] = form
        if form.is_valid():
            hours_before = app.work_hours_per_day
            form.save()
            messages.success(request, ui("Settings saved."))
            if tab == "general" and app.work_hours_per_day != hours_before:
                _rework_harvests()
            appsettings.forget()
            return redirect(f"{request.path}?tab={tab}")

    for form in forms_.values():
        for name in form.errors:
            if name in form.fields:
                form.fields[name].widget.attrs["class"] = (
                    form.fields[name].widget.attrs.get("class", "") + " is-invalid"
                )
    ctx = {
        "tab": tab,
        "forms": forms_,
        "app": app,
        "is_master": master,
        "presets": ThemePreset.objects.all(),
        "tab_list": [
            ("general", "bi-house-gear", ui("Estate profile")),
            ("theme", "bi-palette", ui("Theme")),
            ("subscription", "bi-patch-check", ui("Subscription")),
            ("security", "bi-shield-lock", ui("Security")),
            *([("database", "bi-database", ui("Database"))] if master and settings.DB_SWITCH_ALLOWED else []),
            *([("modules", "bi-toggles", ui("Modules"))] if master else []),
            *([("notifications", "bi-bell", ui("Notifications"))] if master and not settings.MOBILE_APP else []),
            *([("backup", "bi-archive", ui("Backup & restore"))] if master else []),
            *([("activity", "bi-clock-history", ui("Activity log"))] if master else []),
        ],
        "action_labels": {"add": ui("Added"), "change": ui("Changed"), "delete": ui("Deleted")},
        "font_stacks": {str(f.pk): f.css_stack for f in FontChoice.objects.all()},
        "mobile_download": settings.MOBILE_APP,
        "colour_rows": [
            ("primary_color", ui("buttons, links and highlights")),
            ("header_color", ui("the bar at the top of every page")),
            ("background_color", ui("behind the cards - keep it light")),
        ],
        "month_names_json": json.dumps([dt.date(2000, m, 1).strftime("%B") for m in range(1, 13)]),
    }
    ctx.update(extra)
    if tab == "subscription":
        ctx.update(_subscription_ctx(request, app, master))
    if tab == "backup":
        ctx.update(_backup_ctx())
    if tab == "notifications":
        ctx.update(_notifications_ctx())
    if tab == "modules":
        ctx["module_groups"] = modules.grouped(modules.off_keys())
    if tab == "activity":
        logs = ActivityLog.objects.select_related("user")
        if request.GET.get("user", "").isdigit():
            logs = logs.filter(user_id=int(request.GET["user"]))
        if request.GET.get("action") in ("add", "change", "delete"):
            logs = logs.filter(action=request.GET["action"])
        q = request.GET.get("q", "").strip()
        if q:
            logs = logs.filter(Q(summary__icontains=q) | Q(model__icontains=q))
        ctx["logs"] = Paginator(logs, 50).get_page(request.GET.get("page"))
        ctx["log_users"] = get_user_model().objects.filter(activitylog__isnull=False).distinct().order_by("username")
    return render(request, "core/app_settings.html", ctx)


# ---------------------------------------------------------------------------
# App Settings > Subscription: renewal codes (the same method as the Press Management System)
# ---------------------------------------------------------------------------
STATUS_TITLES = {
    "none": N_("Active · no expiry"),
    "active": N_("Active"),
    "grace": N_("Expired · cool-off period"),
    "locked": N_("Expired · app locked"),
}


def apply_renewal_code(request, code):
    """Use a renewal code pasted by an administrator. Returns (renewed, message, ok)."""
    app = AppSettings.load()
    if not str(code or "").strip():
        return False, ui("Paste the renewal code first."), False
    try:
        expires, issued, letters = renewal_codes.read_code(code, app.install_id)
    except renewal_codes.CodeError as exc:
        return False, ui(str(exc), install_id=app.install_id), False
    with transaction.atomic():
        if SubscriptionLog.objects.select_for_update().filter(code=letters).exists():
            return False, ui("This renewal code has already been used. Ask for a new code."), False
        info = subscription.set_expiry(
            expires,
            "code",
            username=request.user.get_username(),
            code=letters,
            note=f"Code made on {subscription.fmt(issued)}",
        )
    if info["status"] in ("active", "none"):
        return True, ui("Subscription renewed. It is now valid till {date}.", date=info["expires_display"]), True
    return (
        False,
        ui(
            "The code was applied, but its date ({date}) has already passed, so the subscription is still expired.",
            date=info["expires_display"],
        ),
        True,
    )


def _subscription_post(request, master):
    """Renew with a code (administrators), make a code or set the date (master login only)."""
    action = request.POST.get("action")
    back = redirect(f"{request.path}?tab=subscription")
    if action == "renew":
        renewed, message, ok = apply_renewal_code(request, request.POST.get("code"))
        if ok:
            (messages.success if renewed else messages.warning)(request, message)
            return back
        return {"renew_error": message, "renew_code": request.POST.get("code", "")}
    if not master:
        return back
    if action == "make_code":
        values = {"install_id": request.POST.get("install_id", ""), "expires_on": request.POST.get("expires_on", "")}
        install_id = renewal_codes.clean_install_id(values["install_id"])
        expires = renewal_codes.parse_input_date(values["expires_on"])
        if not install_id:
            error = ui("Enter the client's Installation ID (10 letters and digits, like K7QMA-2XF4R).")
        elif expires is None:
            error = ui("Pick the new expiry date from the calendar.")
        else:
            try:
                code = renewal_codes.make_code(install_id, expires, timezone.localdate())
            except renewal_codes.CodeError as exc:
                error = ui(str(exc))
            else:
                made = {
                    "code": code,
                    "install_id": install_id,
                    "expires_display": subscription.fmt(expires),
                    "expires_words": subscription.in_words(expires),
                    "this_system": install_id == AppSettings.load().install_id,
                }
                return {"made": made, "make_values": {"install_id": install_id, "expires_on": expires.isoformat()}}
        return {"make_error": error, "make_values": values}
    if action == "set_date":
        new_date = None
        if not request.POST.get("no_expiry"):
            new_date = renewal_codes.parse_input_date(request.POST.get("expires_on"))
            if new_date is None or not 2000 <= new_date.year <= 2179:
                messages.error(request, ui("Choose the expiry date, or tick 'No expiry date'."))
                return back
        info = subscription.set_expiry(
            new_date, "master", username=request.user.get_username(), note=request.POST.get("note", "").strip()
        )
        messages.success(request, ui("Expiry date saved.") + " " + _status_sentence(info))
    return back


def _status_sentence(info):
    if info["status"] == "none":
        return ui("No expiry date is set, so the app never locks.")
    if info["status"] == "active":
        return ui("Everything works. {n} days left.", n=info["days_left"])
    if info["status"] == "grace":
        return ui(
            "Everything still works, but people are warned every day. The app locks on {date}.",
            date=info["lock_display"],
        )
    return ui("Only viewing, reports, exports and printing work until the subscription is renewed.")


def _subscription_ctx(request, app, master):
    info = subscription.state(app)
    ctx = {
        "sub": info,
        "sub_title": ui(STATUS_TITLES[info["status"]]),
        "sub_text": _status_sentence(info),
        "codes_ready": renewal_codes.ready(),
        "support_contact": settings.SUPPORT_CONTACT,
    }
    if master:
        ctx["history"] = SubscriptionLog.objects.all()[:50]
    return ctx


@login_required
@require_POST
def renew(request):
    """The renewal pop-up (any page): an administrator pastes a renewal code. Answers JSON."""
    if not request.user.is_superuser:
        return JsonResponse({"ok": False, "detail": ui("Please ask your administrator to renew the subscription.")})
    renewed, message, ok = apply_renewal_code(request, request.POST.get("code"))
    return JsonResponse({"ok": ok, "renewed": renewed, "detail": message})


# ---------------------------------------------------------------------------
# App Settings > Theme: the whole page in the picked colours before saving
# ---------------------------------------------------------------------------
HEX = re.compile(r"^#[0-9a-fA-F]{6}$")


@login_required
@admin_required
@require_POST
def theme_preview(request):
    colours = [request.POST.get(k, "") for k in ("primary_color", "header_color", "background_color")]
    if not all(HEX.match(c) for c in colours):
        return JsonResponse({"vars": {}}, status=400)
    return JsonResponse({"vars": appsettings.theme_vars(*colours)})


# ---------------------------------------------------------------------------
# App Settings > Modules: turn parts of the app on or off (master login only)
# ---------------------------------------------------------------------------
def _modules_post(request):
    key = request.POST.get("key", "")
    mod = next((m for m in modules.all_modules() if m["key"] == key), None)
    if mod:
        enabled = bool(request.POST.get("enabled"))
        ModuleSetting.objects.update_or_create(key=key, defaults={"enabled": enabled})
        if enabled:
            messages.success(request, ui("{module} is on again for everybody.", module=mod["label"]))
        else:
            messages.success(
                request, ui("{module} is now off for everybody except the master login.", module=mod["label"])
            )
    return redirect(f"{request.path}?tab=modules")


# ---------------------------------------------------------------------------
# App Settings > Backup & restore (master login only; the same method as the Press Management System)
# ---------------------------------------------------------------------------
master_required = user_passes_test(lambda u: u.is_active and is_master(u))


def _backup_ctx():
    app = AppSettings.objects.defer("logo").get(pk=1)
    root = backups.backup_dir(app)
    tools = backups.find_tools()
    postgres = backups.is_postgres()
    usable = postgres and tools["tools"] is not None
    files = backups.list_backups(root)
    for f in files:
        f["kind_label"] = ui(f["kind_label"])
    return {
        "bk": {
            "folder": str(root),
            "folder_setting": app.backup_dir,
            "monthly": app.monthly_backups,
            "yearly": app.yearly_backups,
            "auto": settings.BACKUP_AUTO,
            "database": "PostgreSQL" if postgres else "SQLite",
            "server_version": tools["server"],
            "tools": tools["tools"],
            "format": ui("PostgreSQL dump (.dump)") if usable else ui("JSON (.json)"),
            "format_note": ""
            if usable
            else (
                ui(
                    "pg_dump was not found, so backups are saved in the app's own format. Set PG_BIN_DIR in the .env "
                    "file to the folder that has pg_dump and pg_restore."
                )
                if postgres
                else ui("The database is not PostgreSQL, so backups are saved in the app's own format (.json).")
            ),
            "last_at": app.last_backup_at,
            "last_file": app.last_backup_file,
            "last_error": app.last_backup_error,
            "due": [ui(backups.KINDS[k]) for k in backups.due_kinds(app)],
            "files": files,
            "kinds": [(k, ui(label)) for k, label in backups.KINDS.items()],
        }
    }


def _backup_post(request):
    back = redirect(f"{request.path}?tab=backup")
    action = request.POST.get("action")
    if action == "backup_now":
        try:
            result = backups.make_backup("manual")
        except (backups.BackupError, OSError) as exc:
            messages.error(request, ui("Backup failed: {error}", error=str(exc)))
        else:
            messages.success(request, ui("Backup saved: {file}", file=result["file"]))
            if result["warning"]:
                messages.warning(request, result["warning"])
    elif action == "backup_settings":
        folder = request.POST.get("folder", "").strip()
        if len(folder) > 500:
            messages.error(request, ui("The folder name is too long."))
            return back
        try:
            backups.check_dir(backups.resolve_dir(folder))
        except backups.BackupError as exc:
            messages.error(request, str(exc))
            return back
        AppSettings.objects.filter(pk=1).update(
            backup_dir=folder,
            monthly_backups=bool(request.POST.get("monthly")),
            yearly_backups=bool(request.POST.get("yearly")),
        )
        appsettings.forget()
        messages.success(request, ui("Backup settings saved."))
    elif action == "upload":
        upload = request.FILES.get("backup_file")
        if not upload:
            messages.error(request, ui("Choose a backup file first."))
            return back
        try:
            name = backups.save_upload(upload)
        except (backups.BackupError, OSError) as exc:
            messages.error(request, ui("Upload failed: {error}", error=str(exc)))
        else:
            messages.success(
                request, ui("Uploaded as {file}. Press Restore on it in Backup files to use it.", file=name)
            )
    elif action == "delete":
        names = request.POST.getlist("file")
        if request.POST.get("confirm") != "yes" or not names:
            messages.error(request, ui("Choose the backups to delete and confirm."))
            return back
        deleted, problems = backups.delete_backups(names)
        if deleted:
            messages.success(request, ui("{n} backup(s) deleted.", n=len(deleted)))
        for problem in problems:
            messages.error(request, ui("Not deleted: {error}", error=problem))
    elif action == "restore":
        if request.POST.get("confirm") != "yes":
            messages.error(request, ui("Please confirm the restore."))
            return back
        name = request.POST.get("file", "")
        try:
            result = backups.restore_backup(name)
        except (backups.BackupError, OSError) as exc:
            messages.error(request, ui("Restore failed: {error}", error=str(exc)))
        else:
            messages.success(
                request,
                ui(
                    "Database restored from {file}. The data from before the restore was saved as {safety}.",
                    file=name,
                    safety=result["safety"],
                ),
            )
    return back


@login_required
@master_required
def backup_download(request):
    try:
        path = backups.resolve_file(request.GET.get("file"))
    except backups.BackupError as exc:
        raise Http404(str(exc)) from None
    return FileResponse(open(path, "rb"), as_attachment=True, filename=path.name)  # noqa: SIM115


@login_required
@master_required
@require_POST
def backup_device(request):
    """Back up to this device: a fresh backup handed to the browser, which saves it on the computer / phone /
    tablet in use (in the folder chosen there where the browser can ask). Also kept on the server."""
    from urllib.parse import quote

    try:
        path, kept, warning, temporary = backups.device_backup()
    except (backups.BackupError, OSError) as exc:
        return JsonResponse({"ok": False, "detail": ui("Backup failed: {error}", error=str(exc))}, status=500)
    fh = open(path, "rb")  # noqa: SIM115 - closed by FileResponse
    if temporary:  # made only for this download: gone once it is sent (the open file can still be read)
        try:
            path.unlink()
            path.parent.rmdir()
        except OSError:
            pass
    resp = FileResponse(fh, as_attachment=True, filename=path.name, content_type="application/octet-stream")
    resp["X-Backup-Name"] = path.name
    resp["X-Backup-Kept"] = kept
    resp["X-Backup-Warning"] = quote(warning)
    return resp


@login_required
@master_required
def backup_folders(request):
    """Backup folder > Choose: the folders of the computer the app runs on, one level at a time."""
    try:
        # typed like the setting: empty = the current backup folder, a relative name = inside the project
        typed = request.GET.get("path", "").strip()
        start = str(backups.resolve_dir(typed) if typed else backups.backup_dir())
        return JsonResponse({"ok": True, **backups.list_folders(start)})
    except backups.BackupError as exc:
        return JsonResponse({"ok": False, "detail": str(exc)})


def _db_label(cfg):
    """plantation_db on localhost:5432 (user postgres)"""
    where = cfg.get("HOST") or "localhost"
    if cfg.get("PORT"):
        where += f":{cfg['PORT']}"
    return ui("{name} on {server} (user {user})", name=cfg.get("NAME") or "", server=where, user=cfg.get("USER") or "-")


def _restart_note(request):
    from . import restart

    if restart.schedule():
        messages.info(request, ui("The app restarts in a moment to use it. Reload the page; log in again if asked."))
        return redirect(f"{request.path}?tab=database&restarting=1")
    messages.warning(request, ui("Restart the app now to use it (the database is chosen when the app starts)."))
    return redirect(f"{request.path}?tab=database")


def _database_tab(request):
    """App Settings > Database: which PostgreSQL database holds the real data; test / switch / go back."""
    from config import dbswitch

    from . import dbtarget

    base = settings.DB_SWITCH_DIR
    saved = dbswitch.load(base) or {}
    running = {k: str(settings.DATABASES["default"].get(k) or "") for k in dbswitch.KEYS}
    form = DatabaseForm(request.POST or None, saved=saved)
    report = None
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "db_env":
            dbswitch.clear(base)
            messages.success(request, ui("Back to the database in .env ({db}).", db=_db_label(settings.DB_ENV)))
            return {"redirect": _restart_note(request)}
        if action in ("db_test", "db_switch") and form.is_valid():
            cfg = form.config()
            report = dbtarget.inspect(cfg)
            report["label"] = _db_label(cfg)
            if action == "db_switch" and report["ok"]:
                try:
                    done = dbtarget.prepare(cfg, request.user)
                except Exception as exc:  # noqa: BLE001 - show why, keep using the current database
                    messages.error(request, ui("The database could not be prepared: {error}", error=str(exc)[:300]))
                else:
                    dbswitch.save(base, cfg)
                    text = ui("Switched to {db}.", db=_db_label(cfg))
                    if "master" in done:
                        text += " " + ui("The master login was added to it.")
                    if "admin" in done:
                        text += " " + ui("Your user name and password were added to it as administrator.")
                    if "settings" in done:
                        text += " " + ui("It is a new database: this estate's settings came along, no entries.")
                    messages.success(request, text)
                    return {"redirect": _restart_note(request)}
    return {
        "db_form": form,
        "db_report": report,
        "db_source": settings.DB_SOURCE,
        "db_running": _db_label(running),
        "db_env": _db_label(settings.DB_ENV),
        "db_saved": _db_label(saved) if saved else "",
        "db_pending": bool(saved) != (settings.DB_SOURCE == "chosen")
        or (saved and any(saved.get(k) and saved.get(k) != running.get(k) for k in ("NAME", "HOST", "PORT", "USER"))),
        "db_error": settings.DB_SWITCH_ERROR,
        "db_restarting": request.GET.get("restarting") == "1",
    }


@login_required
@admin_required
def backup(request):
    """Phone app: download all real data as one JSON file (on a server the master login's Backup & restore
    tab is used instead)."""
    if not (settings.MOBILE_APP or request.is_master):
        raise Http404
    # written to a temporary file and streamed from there: a big estate's data never sits in memory twice
    raw = tempfile.TemporaryFile()  # noqa: SIM115 - closed by FileResponse
    out = io.TextIOWrapper(raw, encoding="utf-8", write_through=True)
    call_command(
        "dumpdata",
        "estate",
        "core",
        "auth.user",
        "auth.group",
        database="default",
        indent=1,
        natural_foreign=True,
        stdout=out,
        exclude=["core.activitylog"],
    )
    out.flush()
    out.detach()  # keep the file open for the response
    raw.seek(0)
    return FileResponse(
        raw, as_attachment=True, filename=f"pms-backup-{timezone.localdate()}.json", content_type="application/json"
    )


def _rework_harvests():
    """The hours in a full day changed: harvest per person / per hour is worked out again (real and demo)."""
    from estate import productivity

    productivity.refresh_all("default")
    if demo_service.has_data():
        productivity.refresh_all("demo")


def logo(request):
    app = request.app_settings
    if not app.logo:
        raise Http404
    resp = HttpResponse(bytes(app.logo), content_type=app.logo_type or "image/png")
    resp["Cache-Control"] = "private, max-age=3600"
    resp["X-Content-Type-Options"] = "nosniff"
    return resp


def mobile_server_error(request):
    """Phone app only: an error page with the details to send to Mentors Soft Tech (also kept in
    pms-errors.log in the app's data folder). Plain HTML: templates or the database may be what failed."""
    import html
    import sys
    import traceback

    from django.http import HttpResponseServerError

    details = "".join(traceback.format_exception(*sys.exc_info())) if sys.exc_info()[0] else ""
    return HttpResponseServerError(
        "<!doctype html><html><head><meta name='viewport' content='width=device-width, initial-scale=1'>"
        "<title>Error</title></head><body style='font-family:system-ui,sans-serif;padding:16px'>"
        "<h3>Something went wrong</h3><p>Go back and try again. If it happens again, take a screenshot of "
        "this page and send it to Mentors Soft Tech.</p><p><a href='/'>Back to the app</a></p>"
        f"<pre style='white-space:pre-wrap;font-size:11px;background:#f4f4f4;padding:10px'>{html.escape(details)}</pre>"
        "</body></html>"
    )


# ---------------------------------------------------------------------------
# Notifications (push): each person turns them on per device; the master login sets them up
# ---------------------------------------------------------------------------
def _device_label(request):
    agent = request.META.get("HTTP_USER_AGENT", "")
    browser = next((b for b in ("Edg", "OPR", "Firefox", "Chrome", "Safari") if b in agent), "")
    browser = {"Edg": "Edge", "OPR": "Opera"}.get(browser, browser)
    system = next(
        (
            n
            for k, n in (
                ("Android", "Android"),
                ("iPhone", "iPhone"),
                ("iPad", "iPad"),
                ("Mac", "Mac"),
                ("Windows", "Windows"),
                ("Linux", "Linux"),
            )
            if k in agent
        ),
        "",
    )
    return " - ".join(x for x in (browser, system) if x) or ui("Browser")


@login_required
def notifications(request):
    """Settings > Notifications: turn them on / off on this device, send a test."""
    from . import push

    return render(
        request,
        "core/notifications.html",
        {
            "available": push.available(),
            "devices": PushDevice.objects.filter(user=request.user),
            "public_key": push.public_key() if push.available() else "",
        },
    )


def _json_body(request):
    try:
        return json.loads(request.body or b"{}")
    except ValueError:
        return {}


@login_required
@require_POST
def notification_subscribe(request):
    from . import push

    data = _json_body(request)
    try:
        push.save_device(request.user, data.get("subscription") or {}, _device_label(request))
    except ValueError as exc:
        return JsonResponse({"ok": False, "detail": str(exc)}, status=400)
    return JsonResponse({"ok": True})


@login_required
@require_POST
def notification_unsubscribe(request):
    endpoint = _json_body(request).get("endpoint") or request.POST.get("endpoint") or ""
    qs = PushDevice.objects.filter(endpoint=endpoint)
    if not request.is_master:
        qs = qs.filter(user=request.user)
    if request.POST.get("device", "").isdigit():  # the list of devices (own, or all for the master)
        qs = PushDevice.objects.filter(pk=int(request.POST["device"]))
        if not request.is_master:
            qs = qs.filter(user=request.user)
    qs.delete()
    if request.headers.get("Accept", "").startswith("application/json"):
        return JsonResponse({"ok": True})
    return redirect(request.POST.get("next") or "core:notifications")


@login_required
@require_POST
def notification_test(request):
    from . import push

    n = push.send(
        [request.user],
        ui("PMS notifications work"),
        ui("This device will get the notifications from {estate}.", estate=appsettings.current().estate_name),
        "/",
        tag="pms-test",
    )
    return JsonResponse({"ok": True, "sent": n})


@csrf_exempt
@require_POST
def notification_season(request, token):
    """The notification's "Season over" button: no more of these reminders until the next entry is added.
    The link itself (signed, for 14 days) is the permission, as it comes from the notification."""
    from django.core import signing

    from estate import notifications as notes

    try:
        rule = notes.rule_from_token(token)
    except (signing.BadSignature, notes.m.NotificationRule.DoesNotExist):
        return JsonResponse({"ok": False}, status=400)
    type(rule).objects.filter(pk=rule.pk).update(paused=True)
    return JsonResponse({"ok": True})


def _notifications_ctx():
    from estate import notifications as notes
    from estate.models import NotificationRule

    from . import push

    titles = dict(notes.modules())
    days = dict(WEEKDAYS)
    rules = []
    for r in NotificationRule.objects.select_related("block", "job_type").prefetch_related("users"):
        r.module_title = titles.get(r.module, r.module)
        r.days_text = ui("Every day") if len(r.days) == 7 else ", ".join(ui(days[d])[:3] for d in r.days)
        r.last = r.sent.first()
        rules.append(r)
    return {
        "push_ok": push.available(),
        "rules": rules,
        "devices": PushDevice.objects.select_related("user"),
    }


def _notifications_post(request):
    from estate.models import NotificationRule

    back = redirect(f"{request.path}?tab=notifications")
    action, pk = request.POST.get("action"), request.POST.get("rule", "")
    rule = NotificationRule.objects.filter(pk=int(pk)).first() if pk.isdigit() else None
    if action == "toggle" and rule:
        rule.enabled = not rule.enabled
        rule.save(update_fields=["enabled", "updated_at"])
    elif action == "resume" and rule:
        rule.paused = False
        rule.save(update_fields=["paused", "updated_at"])
    elif action == "pause" and rule:
        rule.paused = True
        rule.save(update_fields=["paused", "updated_at"])
    elif action == "remove_device" and request.POST.get("device", "").isdigit():
        PushDevice.objects.filter(pk=int(request.POST["device"])).delete()
    return back


@login_required
@master_required
def notification_rule(request, pk=None):
    """App Settings > Notifications: add or change a notification."""
    from estate import notifications as notes
    from estate.models import NotificationRule

    rule = get_object_or_404(NotificationRule, pk=pk) if pk else None
    form = NotificationRuleForm(request.POST or None, instance=rule)
    if request.method == "POST" and form.is_valid():
        saved = form.save()
        messages.success(request, ui("Notification saved: {name}", name=saved.name))
        if "test" in request.POST:
            return redirect("core:notification_rule_test_page", pk=saved.pk)
        return redirect(f"{reverse('core:app_settings')}?tab=notifications")
    return render(
        request,
        "core/notification_rule.html",
        {
            "form": form,
            "rule": rule,
            "placeholders": {slug: notes.placeholders(slug) for slug, _t in notes.modules()},
            "module_fields": notes.module_fields(),
        },
    )


@login_required
@master_required
def notification_rule_test(request, pk):
    """Try a notification now (whatever the time): what it says with today's data, sent to this login's
    devices."""
    from estate import notifications as notes
    from estate.models import NotificationRule

    from . import push

    rule = get_object_or_404(NotificationRule, pk=pk)
    today = timezone.localdate()
    records = notes.evaluate(rule, today) if rule.trigger != "new" else None
    happening = records is not None
    if records is None:  # nothing to tell right now: show it with the latest entries
        cfg = notes.get_cfg(rule.module)
        qs = notes._records(rule, cfg)
        last = qs.order_by(f"-{cfg.date_field}").values_list(cfg.date_field, flat=True).first()
        records = list(qs.filter(**{cfg.date_field: last})) if last else []
    title, body = notes.message(rule, records, today)
    sent = 0
    if request.method == "POST":
        sent = push.send([request.user], title, body, notes.link(rule), tag=f"pms-rule-{rule.pk}")
    return render(
        request,
        "core/notification_test.html",
        {
            "rule": rule,
            "title": title,
            "body": body,
            "happening": happening,
            "sent": sent,
            "posted": request.method == "POST",
            "devices": PushDevice.objects.filter(user=request.user).count(),
        },
    )


@login_required
@master_required
@require_POST
def notification_rule_delete(request, pk):
    from estate.models import NotificationRule

    rule = get_object_or_404(NotificationRule, pk=pk)
    messages.success(request, ui("Notification deleted: {name}", name=rule.name))
    rule.delete()
    return redirect(f"{reverse('core:app_settings')}?tab=notifications")
