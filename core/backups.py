"""
Database backups kept in a folder: monthly and yearly dumps made automatically, "Back up now", and
restore (the same method as the Press Management System). App Settings > Backup & restore, master
login only.

Folder layout (the folder is chosen by the master login, default BACKUP_DIR in .env):

    monthly/pms_backup_2026-12.dump        first backup of each month (made automatically)
    yearly/pms_backup_2026.dump            first backup of each year  (made automatically)
    manual/pms_backup_2026-12-01_10-30-00.dump          "Back up now" (and "Back up to this device")
    before-restore/pms_backup_2026-12-01_10-31-00.dump  safety copy made before every restore
    uploaded/pms_backup_2026-12-01_10-32-00.dump        a backup file uploaded from a computer / phone

"Back up to this device" makes a backup and hands it to the browser, so it is saved on whatever computer,
phone or tablet the master login is using (in a folder chosen there, where the browser allows it).

Files are PostgreSQL dumps (pg_dump custom format, restored with pg_restore). If pg_dump can't be
found or fails (or the database is SQLite), the backup is written in the app's own JSON format
instead, so a backup is never skipped. Only the estate's real data is backed up, never the demo data.

Automatic backups: while the app is running it checks every 15 minutes whether this month's and
this year's backup exist and makes them if not (core.middleware.ScheduledBackupMiddleware).
`python manage.py run_backups` does the same from cron / launchd.

A restore replaces all data with the backup's. These stay as they are: the master login, the
subscription (expiry date, history, Installation ID), the theme, these backup settings, and the
people who are logged in (if their login is in the backup).
"""

import glob
import itertools
import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from django.conf import settings
from django.db import connections
from django.utils import timezone

from .dbrouter import DEFAULT_DB, use_db
from .i18n import N_

logger = logging.getLogger(__name__)

PREFIX = "pms_backup_"
KINDS = {
    "monthly": N_("Monthly"),
    "yearly": N_("Yearly"),
    "manual": N_("Back up now"),
    "before-restore": N_("Before a restore"),
    "uploaded": N_("From a device"),
}
EXTS = (".dump", ".json")
FILE_RE = re.compile(r"^(monthly|yearly|manual|before-restore|uploaded)/" + PREFIX + r"[0-9A-Za-z_.-]+\.(dump|json)$")
CANDIDATE_DIRS = [
    "/opt/homebrew/bin",
    "/usr/local/bin",
    "/Applications/Postgres.app/Contents/Versions/latest/bin",
    "/Applications/Postgres.app/Contents/Versions/*/bin",
    "/opt/homebrew/opt/postgresql@*/bin",
    "/usr/local/opt/postgresql@*/bin",
    "/opt/homebrew/opt/libpq/bin",
    "/usr/local/opt/libpq/bin",
    "/Library/PostgreSQL/*/bin",
    "/usr/lib/postgresql/*/bin",
    "/usr/bin",
    "C:/Program Files/PostgreSQL/*/bin",
]
# the apps whose data is backed up (JSON format); the demo data lives in another database
BACKUP_APPS = ("auth", "core", "estate", "reports", "admin")
# rows that a restore never changes (they are put back afterwards)
KEPT_MODELS = ("core.SubscriptionLog",)
SKIPPED_MODELS = ("core.MasterAccount", "core.SubscriptionLog", "auth.Permission")
KEPT_SETTINGS = (
    "install_id",
    "sub_valid_until",
    "backup_dir",
    "monthly_backups",
    "yearly_backups",
    "last_backup_at",
    "last_backup_file",
    "last_backup_error",
    "theme_preset_id",
    "primary_color",
    "header_color",
    "background_color",
    "font_id",
    "base_font_size",
    "push_private_key",  # the devices that turned on notifications keep working after a restore
    "push_public_key",
)

_lock = threading.RLock()
_tools_cache = {"at": 0.0, "value": None}


class BackupError(Exception):
    pass


def _db():
    return connections[DEFAULT_DB]


def _settings_row():
    from .models import AppSettings

    return AppSettings.objects.using(DEFAULT_DB).defer("logo").get_or_create(pk=1)[0]


# ---------------------------------------------------------------------------- folder
def resolve_dir(text):
    """The backup folder as a full path (empty = BACKUP_DIR from settings / .env)."""
    text = (text or "").strip() or settings.BACKUP_DIR
    path = Path(text).expanduser()
    if not path.is_absolute():
        path = Path(settings.BASE_DIR) / path
    return path.resolve()


def backup_dir(app=None):
    return resolve_dir((app or _settings_row()).backup_dir)


def check_dir(path):
    """Create the folder if needed and make sure files can be written in it."""
    try:
        path.mkdir(parents=True, exist_ok=True)
        test = path / ".pms_write_test"
        test.write_text("ok")
        test.unlink()
    except OSError as exc:
        raise BackupError(f"Can't save backups in {path}: {exc.strerror or exc}.") from exc


# ---------------------------------------------------------------------------- pg_dump / pg_restore
def is_postgres():
    return _db().vendor == "postgresql"


def server_version():
    if not is_postgres():
        return None
    try:
        _db().ensure_connection()
        return _db().pg_version // 10000
    except Exception:  # noqa: BLE001 - only informative
        return None


def _tool_version(path):
    try:
        out = subprocess.run([path, "--version"], capture_output=True, text=True, timeout=10).stdout  # noqa: S603
    except (OSError, subprocess.SubprocessError):
        return None
    match = re.search(r"(\d+)(?:\.\d+)*", out or "")
    return int(match.group(1)) if match else None


def find_tools(refresh=False):
    """pg_dump + pg_restore from one folder, new enough for the database server (or None)."""
    if not refresh and _tools_cache["value"] is not None and time.time() - _tools_cache["at"] < 300:
        return _tools_cache["value"]
    exe = ".exe" if os.name == "nt" else ""
    folders = []
    if settings.PG_BIN_DIR:
        folders.append(os.path.expanduser(settings.PG_BIN_DIR))
    on_path = shutil.which("pg_dump")
    if on_path:
        folders.append(os.path.dirname(on_path))
    for pattern in CANDIDATE_DIRS:
        folders.extend(sorted(glob.glob(pattern), reverse=True))
    found, seen = [], set()
    for folder in folders:
        dump, restore = os.path.join(folder, "pg_dump" + exe), os.path.join(folder, "pg_restore" + exe)
        if not (os.path.isfile(dump) and os.access(dump, os.X_OK) and os.path.isfile(restore)):
            continue
        real = os.path.realpath(dump)
        if real in seen:
            continue
        seen.add(real)
        version = _tool_version(dump)
        if version:
            found.append({"pg_dump": dump, "pg_restore": restore, "version": version})
    server = server_version()
    choice = None
    if found:
        good = [t for t in found if server is None or t["version"] >= server]
        choice = good[0] if good else max(found, key=lambda t: t["version"])
    value = {"tools": choice, "server": server}
    _tools_cache.update(at=time.time(), value=value)
    return value


def _pg_env():
    db = _db().settings_dict
    env = os.environ.copy()
    for key, var in (("HOST", "PGHOST"), ("PORT", "PGPORT"), ("USER", "PGUSER"), ("PASSWORD", "PGPASSWORD")):
        if db.get(key):
            env[var] = str(db[key])
    return env, str(db["NAME"])


def _last_line(text):
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    return (lines[-1] if lines else "unknown error")[:300]


def _pg_dump(tools, target):
    env, name = _pg_env()
    part = target.with_name(target.name + ".part")
    cmd = [
        tools["pg_dump"],
        "--format=custom",
        "--no-owner",
        "--no-privileges",
        "--exclude-table-data=django_session",
        f"--file={part}",
        f"--dbname={name}",
    ]
    try:
        result = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=3600)  # noqa: S603
    except (OSError, subprocess.SubprocessError) as exc:
        part.unlink(missing_ok=True)
        raise BackupError(f"pg_dump could not run ({exc})") from exc
    if result.returncode != 0 or not part.exists() or part.stat().st_size == 0:
        part.unlink(missing_ok=True)
        raise BackupError(f"pg_dump failed: {_last_line(result.stderr)}")
    os.replace(part, target)
    return target


# ---------------------------------------------------------------------------- the app's own format (JSON)
def _backup_models():
    """Every model whose rows go into a JSON backup (the master login and subscription history don't)."""
    from django.apps import apps

    skipped = {m.lower() for m in SKIPPED_MODELS}
    out = []
    for label in BACKUP_APPS:
        try:
            config = apps.get_app_config(label)
        except LookupError:
            continue
        for model in config.get_models():
            if model._meta.label_lower in skipped or model._meta.proxy or not model._meta.managed:
                continue
            out.append(model)
    return out


def _json_dump(target):
    from django.contrib.auth import get_user_model
    from django.core import serializers

    User = get_user_model()
    querysets = []
    for model in _backup_models():
        qs = model._default_manager.using(DEFAULT_DB).order_by("pk")
        if model is User:
            qs = qs.filter(master_account__isnull=True)  # the master login is never in a backup
        querysets.append(qs.iterator(chunk_size=2000))
    part = target.with_name(target.name + ".part")
    with open(part, "w", encoding="utf-8") as fh:
        serializers.serialize("json", itertools.chain(*querysets), indent=1, stream=fh, use_natural_foreign_keys=True)
    os.replace(part, target)
    return target


def _flush_backup_tables():
    """Empty the tables a JSON backup fills (with their links); the demo database is not touched."""
    from django.core.management.color import no_style

    conn = _db()
    tables = set()
    for model in _backup_models():
        tables.add(model._meta.db_table)
        for field in model._meta.local_many_to_many:
            tables.add(field.remote_field.through._meta.db_table)
    existing = set(conn.introspection.table_names())
    tables &= existing
    statements = conn.ops.sql_flush(no_style(), sorted(tables), reset_sequences=False, allow_cascade=True)
    conn.ops.execute_sql_flush(statements)


def restore_json(path, kept=None):
    """Replace the data with a JSON backup's. Raises BackupError with a message for the user."""
    from django.contrib.auth import get_user_model
    from django.core import serializers
    from django.core.management.color import no_style
    from django.db import transaction

    from .models import MasterAccount

    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        if not isinstance(data, list):
            raise ValueError
    except (OSError, ValueError) as exc:
        raise BackupError("This backup file can't be read (it is not a complete JSON backup).") from exc
    User = get_user_model()
    conn = _db()
    with transaction.atomic(using=DEFAULT_DB):
        _flush_backup_tables()
        master = (kept or {}).get("master")
        if master:
            # back first: records the master made point to it by its user name
            taken = {row.get("pk") for row in data if isinstance(row, dict) and row.get("model") == "auth.user"}
            user = User(pk=None if master["pk"] in taken else master["pk"])
            for field, value in master.items():
                if field != "pk":
                    setattr(user, field, value)
            user.save(using=DEFAULT_DB)
            MasterAccount.objects.using(DEFAULT_DB).create(user=user)
        models, later = {User}, []
        try:
            for obj in serializers.deserialize(
                "python", data, using=DEFAULT_DB, ignorenonexistent=True, handle_forward_references=True
            ):
                obj.save(using=DEFAULT_DB)
                models.add(type(obj.object))
                if obj.deferred_fields:
                    later.append(obj)
            for obj in later:
                obj.save_deferred_fields(using=DEFAULT_DB)
            conn.check_constraints(table_names=[m._meta.db_table for m in models])
        except Exception as exc:  # noqa: BLE001 - a broken file: nothing is changed (rolled back)
            raise BackupError(f"This backup file can't be restored, nothing was changed: {exc}") from exc
        with conn.cursor() as cursor:
            for sql in conn.ops.sequence_reset_sql(no_style(), list(models)):
                cursor.execute(sql)


# ---------------------------------------------------------------------------- making backups
def _stamp(kind, now):
    if kind == "monthly":
        return now.strftime("%Y-%m")
    if kind == "yearly":
        return now.strftime("%Y")
    return now.strftime("%Y-%m-%d_%H-%M-%S")


def _existing(folder, stamp):
    for ext in EXTS:
        path = folder / f"{PREFIX}{stamp}{ext}"
        if path.exists():
            return path
    return None


def _record(app, root, path, problem):
    from .models import AppSettings

    changes = {
        "last_backup_at": timezone.now(),
        "last_backup_file": str(path.relative_to(root)) if path else app.last_backup_file,
        "last_backup_error": problem,
    }
    AppSettings.objects.using(DEFAULT_DB).filter(pk=app.pk).update(**changes)


def make_backup(kind="manual", copy_from=None):
    """Write one backup file. Returns {"file": "monthly/pms_backup_2026-12.dump", ...}."""
    if kind not in KINDS:
        raise BackupError("Unknown kind of backup.")
    with _lock, use_db(DEFAULT_DB):
        app = _settings_row()
        root = backup_dir(app)
        folder = root / kind
        check_dir(folder)
        stamp = _stamp(kind, timezone.localtime())
        if kind in ("monthly", "yearly") and _existing(folder, stamp):
            path = _existing(folder, stamp)
            return {"file": str(path.relative_to(root)), "kind": kind, "made": False, "warning": ""}
        base = folder / f"{PREFIX}{stamp}"
        n = 1
        while _existing(folder, base.name[len(PREFIX) :]):
            n += 1
            base = folder / f"{PREFIX}{stamp}_{n}"
        if copy_from is not None and copy_from.exists():
            path, warning = Path(str(base) + copy_from.suffix), ""
            shutil.copy2(copy_from, path)
        else:
            path, warning = _write(base)
        _record(app, root, path, warning)
        return {"file": str(path.relative_to(root)), "kind": kind, "made": True, "warning": warning}


def _write(base):
    """The data into base + .dump (pg_dump) or, if that can't be done, base + .json: (path, warning)."""
    warning, path = "", None
    if is_postgres():
        tools = find_tools()["tools"]
        if tools:
            try:
                path = _pg_dump(tools, Path(str(base) + ".dump"))
            except BackupError as exc:
                warning = str(exc)
        else:
            warning = "pg_dump was not found (set PG_BIN_DIR in the .env file to its folder)"
    if path is None:
        path = _json_dump(Path(str(base) + ".json"))
        warning = (warning + "; saved in the app's own format (.json) instead") if warning else ""
    return path, warning


def device_backup():
    """Back up to this device: a backup for the browser to save on the computer / phone in use.
    Returns (path, kept, warning, temporary): it is also kept on the server as a "Back up now" backup
    (kept = its name there); if the server's backup folder can't be used, it is made in a temporary
    folder just for this download (temporary = True: the caller deletes it)."""
    try:
        result = make_backup("manual")
        return resolve_file(result["file"]), result["file"], result["warning"], False
    except BackupError as exc:
        folder_problem = str(exc)
    with _lock, use_db(DEFAULT_DB):
        tmp = Path(tempfile.mkdtemp(prefix="pms_backup_"))
        path, warning = _write(tmp / f"{PREFIX}{_stamp('manual', timezone.localtime())}")
    note = f"Not kept on the server: {folder_problem}"
    return path, "", f"{warning}; {note}" if warning else note, True


def save_upload(upload):
    """A backup file chosen on a computer / phone, put in the backup folder (uploaded/) so it can be
    restored. The kind is told from the contents, not the name: PostgreSQL dump or the app's JSON."""
    head = b""
    for chunk in upload.chunks(64 * 1024):
        head = chunk[:64]
        break
    upload.seek(0)
    if head.startswith(b"PGDMP"):
        ext = ".dump"
    elif head.lstrip()[:1] == b"[":
        ext = ".json"
    else:
        raise BackupError("This is not a backup file of this app (.dump or .json).")
    with use_db(DEFAULT_DB):
        root = backup_dir()
    folder = root / "uploaded"
    check_dir(folder)
    stamp = _stamp("uploaded", timezone.localtime())
    target, n = folder / f"{PREFIX}{stamp}{ext}", 1
    while target.exists():
        n += 1
        target = folder / f"{PREFIX}{stamp}_{n}{ext}"
    part = target.with_name(target.name + ".part")
    with open(part, "wb") as fh:
        for chunk in upload.chunks():
            fh.write(chunk)
    os.replace(part, target)
    return str(target.relative_to(root))


def list_folders(text):
    """App Settings > Backup folder > Choose: the folders inside a folder of the computer the app runs on.
    {"path", "parent", "folders": [{"name", "path"}], "writable"}; hidden folders are left out."""
    path = Path(text).expanduser() if text else Path.home()
    try:
        path = path.resolve()
        while not path.is_dir() and path != path.parent:  # a folder that doesn't exist yet: its parent
            path = path.parent
        names = sorted(
            (e.name for e in os.scandir(path) if not e.name.startswith(".") and e.is_dir(follow_symlinks=True)),
            key=str.lower,
        )
    except OSError as exc:
        raise BackupError(f"Can't open {path}: {exc.strerror or exc}.") from exc
    return {
        "path": str(path),
        "parent": str(path.parent) if path.parent != path else "",
        "folders": [{"name": n, "path": str(path / n)} for n in names[:500]],
        "writable": os.access(path, os.W_OK),
    }


def due_kinds(app=None):
    app = app or _settings_row()
    root, now = backup_dir(app), timezone.localtime()
    due = []
    if app.monthly_backups and not _existing(root / "monthly", _stamp("monthly", now)):
        due.append("monthly")
    if app.yearly_backups and not _existing(root / "yearly", _stamp("yearly", now)):
        due.append("yearly")
    return due


@contextmanager
def _folder_lock(root):
    """Stops two programs (the app and a cron job) making the same backup at once."""
    lock = root / ".backup.lock"
    try:
        root.mkdir(parents=True, exist_ok=True)
        if lock.exists() and time.time() - lock.stat().st_mtime > 3 * 3600:
            lock.unlink(missing_ok=True)  # left behind by a program that stopped half-way
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        yield False
        return
    except OSError:
        yield True  # folder problems are reported by make_backup
        return
    try:
        os.write(fd, str(os.getpid()).encode())
        os.close(fd)
        yield True
    finally:
        lock.unlink(missing_ok=True)


def run_due_backups():
    """Make this month's / this year's backup if it isn't there yet. Returns what was made."""
    from .models import AppSettings

    if not _lock.acquire(blocking=False):
        return []
    try:
        with use_db(DEFAULT_DB):
            app = _settings_row()
            due = due_kinds(app)
            if not due:
                return []
            made, first = [], None
            with _folder_lock(backup_dir(app)) as got_it:
                if not got_it:
                    return []
                for kind in due:
                    try:
                        # on 1 January both are due: the yearly one is a copy of the monthly one
                        result = make_backup(kind, copy_from=first)
                        made.append(result)
                        if first is None:
                            first = backup_dir(app) / result["file"]
                    except Exception as exc:  # noqa: BLE001 - keep the reason for the master's page
                        logger.exception("%s backup failed", kind)
                        AppSettings.objects.using(DEFAULT_DB).filter(pk=app.pk).update(
                            last_backup_error=f"{KINDS[kind]} backup failed: {exc}"
                        )
            return made
    finally:
        _lock.release()


_last_check = {"at": None}
CHECK_EVERY = 15 * 60


def maybe_run_scheduled():
    """Called on requests: at most every 15 minutes, check for due backups in the background."""
    if not getattr(settings, "BACKUP_AUTO", True):
        return
    now = time.monotonic()
    if _last_check["at"] is not None and now - _last_check["at"] < CHECK_EVERY:
        return
    _last_check["at"] = now
    threading.Thread(target=_scheduled, name="pms-backup", daemon=True).start()


def _scheduled():
    try:
        run_due_backups()
    except Exception:  # noqa: BLE001 - a background job must never crash the app
        logger.exception("Scheduled backup check failed")
    finally:
        connections.close_all()


# ---------------------------------------------------------------------------- listing
def list_backups(root=None):
    root = root or backup_dir()
    files = []
    for kind, label in KINDS.items():
        folder = root / kind
        if not folder.is_dir():
            continue
        for path in folder.iterdir():
            if not (path.is_file() and path.name.startswith(PREFIX) and path.suffix in EXTS):
                continue
            info = path.stat()
            files.append(
                {
                    "file": f"{kind}/{path.name}",
                    "kind": kind,
                    "kind_label": label,
                    "name": path.name,
                    "size": info.st_size,
                    "format": "PostgreSQL" if path.suffix == ".dump" else "JSON",
                    "modified": timezone.localtime(
                        datetime.fromtimestamp(info.st_mtime, tz=timezone.get_current_timezone())
                    ),
                }
            )
    files.sort(key=lambda f: f["modified"], reverse=True)
    return files


def resolve_file(rel, root=None):
    """A backup file inside the backup folder (anything else is refused)."""
    root = root or backup_dir()
    rel = str(rel or "").replace("\\", "/").strip()
    if not FILE_RE.match(rel):
        raise BackupError("Unknown backup file.")
    path = (root / rel).resolve()
    if root.resolve() not in path.parents or not path.is_file():
        raise BackupError("This backup file is not in the backup folder any more.")
    return path


def delete_backups(names, root=None):
    """Delete backup files (master login: App Settings > Backup & restore). Only files of the backup folder
    can be deleted. Returns (deleted names, problems)."""
    root = root or backup_dir()
    deleted, problems = [], []
    with _lock:
        for rel in dict.fromkeys(names):
            try:
                path = resolve_file(rel, root)
                path.unlink()
            except (BackupError, OSError) as exc:
                problems.append(f"{rel}: {exc}")
                continue
            deleted.append(rel)
    return deleted, problems


# ---------------------------------------------------------------------------- restore
def _keep():
    """What stays as it is during a restore."""
    from django.apps import apps
    from django.contrib.sessions.models import Session
    from django.core import serializers

    from .master import master_user

    rows = [obj for label in KEPT_MODELS for obj in apps.get_model(label).objects.using(DEFAULT_DB).all()]
    master = master_user(DEFAULT_DB)
    fields = [
        "username",
        "password",
        "first_name",
        "last_name",
        "email",
        "is_active",
        "is_staff",
        "is_superuser",
        "last_login",
        "date_joined",
    ]
    app = _settings_row()
    return {
        "rows": serializers.serialize("json", rows),
        "sessions": list(Session.objects.using(DEFAULT_DB).values("session_key", "session_data", "expire_date")),
        "master": {"pk": master.pk, **{f: getattr(master, f) for f in fields}} if master else None,
        "settings": {f: getattr(app, f) for f in KEPT_SETTINGS},
    }


def _drop_tables_of_unapplied_migrations():
    """A backup made before an update lacks newer tables; drop them so `migrate` can create them."""
    from django.db.migrations.executor import MigrationExecutor
    from django.db.migrations.operations import CreateModel

    conn = _db()
    executor = MigrationExecutor(conn)
    plan = executor.migration_plan(executor.loader.graph.leaf_nodes())
    existing = set(conn.introspection.table_names())
    drop = []
    for migration, backwards in plan:
        if backwards:
            continue
        for op in migration.operations:
            if isinstance(op, CreateModel):
                table = op.options.get("db_table") or f"{migration.app_label}_{op.name_lower}"
                if table in existing:
                    drop.append(table)
    if drop:
        with conn.cursor() as cursor:
            for table in drop:
                cursor.execute(f'DROP TABLE IF EXISTS "{table}" CASCADE')


def _put_back(kept):
    from django.apps import apps
    from django.contrib.auth import get_user_model
    from django.contrib.sessions.models import Session
    from django.core import serializers
    from django.core.management import call_command
    from django.core.management.color import no_style
    from django.db import transaction

    from .models import AppSettings, FontChoice, MasterAccount, ThemePreset

    if is_postgres():
        _drop_tables_of_unapplied_migrations()
    call_command("migrate", database=DEFAULT_DB, interactive=False, verbosity=0)
    models = [apps.get_model(label) for label in KEPT_MODELS]
    with transaction.atomic(using=DEFAULT_DB):
        for model in models:
            model.objects.using(DEFAULT_DB).all().delete()
        for obj in serializers.deserialize("json", kept["rows"]):
            obj.save(using=DEFAULT_DB)
        with _db().cursor() as cursor:
            for sql in _db().ops.sequence_reset_sql(no_style(), models):
                cursor.execute(sql)
        master = kept["master"]
        if master:
            User = get_user_model()
            users = User.objects.using(DEFAULT_DB)
            user = users.filter(username=master["username"]).first()
            if user is None:
                # same number as before when it is free, so the master stays logged in
                pk = master["pk"] if not users.filter(pk=master["pk"]).exists() else None
                user = User(pk=pk, username=master["username"])
            for field, value in master.items():
                if field != "pk":
                    setattr(user, field, value)
            user.save(using=DEFAULT_DB)
            MasterAccount.objects.using(DEFAULT_DB).exclude(user=user).delete()
            MasterAccount.objects.using(DEFAULT_DB).get_or_create(user=user)
            with _db().cursor() as cursor:
                for sql in _db().ops.sequence_reset_sql(no_style(), [User]):
                    cursor.execute(sql)
        values = dict(kept["settings"])
        if (
            values.get("theme_preset_id")
            and not ThemePreset.objects.using(DEFAULT_DB).filter(pk=values["theme_preset_id"]).exists()
        ):
            values["theme_preset_id"] = None
        if values.get("font_id") and not FontChoice.objects.using(DEFAULT_DB).filter(pk=values["font_id"]).exists():
            values["font_id"] = None
        AppSettings.objects.using(DEFAULT_DB).get_or_create(pk=1)
        AppSettings.objects.using(DEFAULT_DB).filter(pk=1).update(**values)
        Session.objects.using(DEFAULT_DB).bulk_create([Session(**s) for s in kept["sessions"]], ignore_conflicts=True)


def _pg_restore(path):
    tools = find_tools()["tools"]
    if not tools:
        raise BackupError("pg_restore was not found (set PG_BIN_DIR in the .env file to its folder).")
    env, name = _pg_env()
    # other connections to this database would stop the tables being replaced
    with _db().cursor() as cursor:
        cursor.execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
            "WHERE datname = current_database() AND pid <> pg_backend_pid() AND usename = current_user"
        )
    connections.close_all()
    cmd = [
        tools["pg_restore"],
        "--clean",
        "--if-exists",
        "--no-owner",
        "--no-privileges",
        "--single-transaction",
        f"--dbname={name}",
        str(path),
    ]
    try:
        result = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=3600)  # noqa: S603
    except (OSError, subprocess.SubprocessError) as exc:
        raise BackupError(f"pg_restore could not run ({exc}). Nothing was changed.") from exc
    if result.returncode != 0:
        raise BackupError(f"pg_restore failed, nothing was changed: {_last_line(result.stderr)}")


def restore_backup(rel):
    """Replace the data with a backup file's. A safety backup of the current data is made first."""
    from . import appsettings

    path = resolve_file(rel)
    with _lock, use_db(DEFAULT_DB):
        safety = make_backup("before-restore")
        kept = _keep()
        if path.suffix == ".dump":
            if not is_postgres():
                raise BackupError("A PostgreSQL backup (.dump) can only be restored into a PostgreSQL database.")
            _pg_restore(path)
        else:
            restore_json(path, kept)
        _put_back(kept)
        appsettings.forget()
    return {"safety": safety["file"]}
