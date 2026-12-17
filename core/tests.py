import datetime as dt
import io
import shutil
import tempfile
import time
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone

from . import renewal_codes, subscription
from .models import ActivityLog, AppSettings, MasterAccount, ModuleSetting, SubscriptionLog

SECRET = "test-renewal-secret-0123456789"


class Base(TestCase):
    def setUp(self):
        User = get_user_model()
        self.admin = User.objects.create_superuser("admin", "admin@example.com", "pw")
        self.writer = User.objects.create_user("writer", password="pw")
        self.app = AppSettings.load()
        self.today = timezone.localdate()

    def set_app(self, **kw):
        AppSettings.objects.filter(pk=1).update(**kw)

    def make_master(self):
        """The test database has its own master login (made by migrate); a known password for the tests."""
        master = MasterAccount.objects.select_related("user").first().user
        master.set_password("pw")
        master.save()
        return master


# ---------------------------------------------------------------------------
# Subscription: renewal codes, cool-off, lock, master login
# ---------------------------------------------------------------------------
@override_settings(RENEWAL_SECRET=SECRET, SUBSCRIPTION_GRACE_DAYS=15)
class SubscriptionTests(Base):
    def install_id(self):
        self.client.force_login(self.writer)
        self.client.get("/")  # the first request gives the installation its ID
        return AppSettings.load().install_id

    def test_states(self):
        self.set_app(sub_valid_until=None)
        self.assertEqual(subscription.state(AppSettings.load())["status"], "none")
        for days_ago, status in ((-10, "active"), (0, "active"), (1, "grace"), (15, "grace"), (16, "locked")):
            self.set_app(sub_valid_until=self.today - dt.timedelta(days=days_ago))
            self.assertEqual(subscription.state(AppSettings.load())["status"], status, days_ago)

    def test_locked_blocks_saving_but_not_viewing(self):
        self.set_app(sub_valid_until=self.today - dt.timedelta(days=30))
        self.client.force_login(self.writer)
        self.assertContains(self.client.get("/m/harvests/"), "the app is locked")
        self.assertEqual(self.client.get("/m/employees/export/").status_code, 200)
        resp = self.client.post(
            "/m/blocks/add/", {"name": "New block", "area_acres": "1", "plant_count": "0"}, follow=True
        )
        self.assertContains(resp, "nothing can be saved")
        from estate.models import Block

        self.assertFalse(Block.objects.exists())
        # the master login is never locked
        self.client.force_login(self.make_master())
        self.client.post("/m/blocks/add/", {"name": "Master block", "area_acres": "1", "plant_count": "0"})
        self.assertTrue(Block.objects.filter(name="Master block").exists())

    def test_grace_warns_but_saves(self):
        self.set_app(sub_valid_until=self.today - dt.timedelta(days=3))
        self.client.force_login(self.writer)
        page = self.client.get("/")
        self.assertContains(page, "Subscription expired on")
        self.assertContains(page, "subscription-state")
        self.client.post("/m/blocks/add/", {"name": "Grace block", "area_acres": "1", "plant_count": "0"})
        from estate.models import Block

        self.assertTrue(Block.objects.filter(name="Grace block").exists())

    def test_renewal_code_works_once_only_here(self):
        install_id = self.install_id()
        self.assertRegex(install_id, r"^[0-9A-Z]{5}-[0-9A-Z]{5}$")
        self.set_app(sub_valid_until=self.today - dt.timedelta(days=40))  # locked
        new = self.today + dt.timedelta(days=365)
        code = renewal_codes.make_code(install_id, new, self.today)
        self.client.force_login(self.admin)
        resp = self.client.post("/settings/app/", {"tab": "subscription", "action": "renew", "code": code}, follow=True)
        self.assertContains(resp, "Subscription renewed")
        self.assertEqual(AppSettings.load().sub_valid_until, new)
        log = SubscriptionLog.objects.first()
        self.assertEqual((log.source, log.username, log.new_date), ("code", "admin", new))
        # used once
        resp = self.client.post("/settings/app/", {"tab": "subscription", "action": "renew", "code": code})
        self.assertContains(resp, "already been used")
        # made for another installation, or changed by hand
        other = renewal_codes.make_code("AAAAA-BBBBB", new, self.today)
        resp = self.client.post("/settings/app/", {"tab": "subscription", "action": "renew", "code": other})
        self.assertContains(resp, "not valid for this system")
        letters = code.replace("-", "")
        tampered = letters[:7] + ("Q" if letters[7] != "Q" else "R") + letters[8:]  # one letter changed by hand
        with self.assertRaises(renewal_codes.CodeError):
            renewal_codes.read_code(tampered, install_id)

    def test_renew_from_the_pop_up(self):
        install_id = self.install_id()
        self.set_app(sub_valid_until=self.today - dt.timedelta(days=40))
        code = renewal_codes.make_code(install_id, self.today + dt.timedelta(days=30), self.today)
        self.client.force_login(self.writer)  # only administrators renew
        self.assertFalse(self.client.post("/settings/subscription/renew/", {"code": code}).json()["ok"])
        self.client.force_login(self.admin)
        data = self.client.post("/settings/subscription/renew/", {"code": code}).json()
        self.assertTrue(data["renewed"], data)
        self.assertEqual(subscription.state(AppSettings.load())["status"], "active")

    def test_codes_need_the_secret(self):
        with override_settings(RENEWAL_SECRET=""):
            with self.assertRaises(renewal_codes.CodeError):
                renewal_codes.make_code("AAAAA-BBBBB", self.today, self.today)
            self.client.force_login(self.admin)
            self.assertContains(self.client.get("/settings/app/?tab=subscription"), "RENEWAL_SECRET is missing")

    def test_only_the_master_makes_codes_and_sets_the_date(self):
        install_id = self.install_id()
        self.client.force_login(self.admin)
        page = self.client.get("/settings/app/?tab=subscription")
        self.assertNotContains(page, "Make a renewal code")
        self.client.post("/settings/app/", {"tab": "subscription", "action": "set_date", "expires_on": "2099-01-01"})
        self.assertNotEqual(AppSettings.load().sub_valid_until, dt.date(2099, 1, 1))
        self.client.force_login(self.make_master())
        page = self.client.get("/settings/app/?tab=subscription")
        self.assertContains(page, "Make a renewal code")
        resp = self.client.post(
            "/settings/app/",
            {
                "tab": "subscription",
                "action": "make_code",
                "install_id": install_id.lower(),
                "expires_on": "2029-12-09",
            },
        )
        self.assertContains(resp, "9 December 2029")
        code = resp.context["made"]["code"]
        self.assertEqual(renewal_codes.read_code(code, install_id)[0], dt.date(2029, 12, 9))
        self.client.post(
            "/settings/app/",
            {"tab": "subscription", "action": "set_date", "expires_on": "2031-03-31", "note": "Paid 2031"},
        )
        self.assertEqual(AppSettings.load().sub_valid_until, dt.date(2031, 3, 31))
        self.client.post("/settings/app/", {"tab": "subscription", "action": "set_date", "no_expiry": "1"})
        self.assertIsNone(AppSettings.load().sub_valid_until)
        history = self.client.get("/settings/app/?tab=subscription")
        self.assertContains(history, "Paid 2031")
        self.assertContains(history, "Master login")

    def test_master_is_hidden_from_administrators(self):
        master = self.make_master()
        self.client.force_login(self.admin)
        users = self.client.get("/admin/auth/user/")
        self.assertNotContains(users, f">{master.username}<")
        self.assertEqual(self.client.get(f"/admin/auth/user/{master.pk}/change/").status_code, 302)
        self.assertEqual(self.client.get("/settings/app/?tab=backup").context["tab"], "general")
        self.client.force_login(master)
        self.assertContains(self.client.get("/admin/auth/user/"), f">{master.username}<")

    def test_make_renewal_code_command(self):
        out = io.StringIO()
        from django.core.management import call_command

        call_command("make_renewal_code", "k7qma-2xf4r", "09/12/2029", stdout=out)
        code = out.getvalue().split("Renewal code    : ")[1].strip()
        self.assertEqual(renewal_codes.read_code(code, "K7QMA-2XF4R")[0], dt.date(2029, 12, 9))


class AppSettingsPageTests(Base):
    def test_only_administrators(self):
        self.client.force_login(self.writer)
        self.assertEqual(self.client.get("/settings/app/").status_code, 302)
        self.client.force_login(self.admin)
        for tab in ("general", "theme", "subscription", "security"):
            self.assertEqual(self.client.get(f"/settings/app/?tab={tab}").context["tab"], tab)
        self.assertEqual(self.client.get("/settings/app/backup/").status_code, 404)  # phone app only

    def test_database_activity_and_backup_only_for_the_master(self):
        self.client.force_login(self.admin)
        page = self.client.get("/settings/app/")
        for tab in ("database", "modules", "backup", "activity"):
            self.assertNotContains(page, f'href="?tab={tab}"')
            self.assertEqual(self.client.get(f"/settings/app/?tab={tab}").context["tab"], "general", tab)
        self.client.post("/settings/app/", {"tab": "database", "action": "db_env"})
        self.assertEqual(self.client.get("/admin/core/activitylog/").status_code, 403)
        self.client.force_login(self.make_master())
        page = self.client.get("/settings/app/")
        for tab in ("modules", "backup", "activity"):
            self.assertContains(page, f'href="?tab={tab}"')
            self.assertEqual(self.client.get(f"/settings/app/?tab={tab}").context["tab"], tab)
        self.assertEqual(self.client.get("/admin/core/activitylog/").status_code, 200)

    def test_any_theme_colour_with_readable_text(self):
        self.client.force_login(self.admin)
        base = {"tab": "theme", "header_color": "#fff59d", "background_color": "#f3f6fa", "base_font_size": 16}
        self.client.post("/settings/app/", {**base, "primary_color": "#ffeb3b"})
        app = AppSettings.load()
        self.assertEqual((app.primary_color, app.header_color), ("#ffeb3b", "#fff59d"))
        page = self.client.get("/")
        self.assertContains(page, "--pms-on-green:#1f2328")  # dark text on a yellow button
        self.assertContains(page, "--pms-on-head:#1f2328")
        self.client.post("/settings/app/", {**base, "primary_color": "#1d4e89", "background_color": "#101010"})
        self.assertNotEqual(AppSettings.load().background_color, "#101010")  # page background must stay light
        preview = self.client.post(
            "/settings/app/theme-preview/",
            {"primary_color": "#1d4e89", "header_color": "#163c69", "background_color": "#f3f6fa"},
        ).json()
        self.assertEqual(preview["vars"]["--pms-on-green"], "#ffffff")
        self.assertContains(self.client.get("/settings/app/?tab=theme"), 'id="cp-palette"')

    def test_password_boxes_get_the_eye(self):
        self.assertContains(self.client.get("/login/"), "js/password-eye.js")
        self.client.force_login(self.admin)
        self.assertContains(self.client.get("/admin/auth/user/add/"), "js/password-eye.js")

    def test_profile_logo_and_text_size(self):
        from PIL import Image

        buf = io.BytesIO()
        Image.new("RGB", (40, 20), "green").save(buf, "PNG")
        buf.name = "logo.png"
        buf.seek(0)
        self.client.force_login(self.admin)
        self.client.post(
            "/settings/app/",
            {
                "tab": "general",
                "estate_name": "Green Valley",
                "currency_symbol": "₹",
                "financial_year_start_month": 4,
                "crop_season_start_month": 8,
                "employee_code_prefix": "GV",
                "batch_no_prefix": "PB",
                "work_hours_per_day": "8",
                "pay_period": "month",
                "pay_week_start": 6,
                "pay_day": 5,
                "whatsapp_country_code": "91",
                "whatsapp_number": "94470 11111",
                "logo_file": buf,
            },
        )
        app = AppSettings.load()
        self.assertEqual((app.estate_name, app.logo_type), ("Green Valley", "image/png"))
        self.assertEqual((app.pay_period, app.pay_week_start, app.pay_day), ("month", 6, 5))
        self.assertEqual(app.whatsapp_number, "94470 11111")
        self.assertEqual(self.client.get("/settings/logo/")["Content-Type"], "image/png")
        self.assertEqual(self.client.get("/m/employees/pdf/").status_code, 200)  # PDF header with the logo
        self.client.post("/settings/text-size/", {"size": 130})
        self.assertContains(self.client.get("/"), "--pms-size:19.5px")

    def test_activity_log_records_real_changes(self):
        self.client.force_login(self.writer)
        self.client.post("/m/blocks/add/", {"name": "Block Z", "area_acres": "1", "plant_count": "0"})
        log = ActivityLog.objects.filter(model__icontains="block").first()
        self.assertIsNotNone(log)
        self.assertEqual((log.user, log.action), (self.writer, "add"))


# ---------------------------------------------------------------------------
# App Settings > Modules: the master login turns modules off / on
# ---------------------------------------------------------------------------
class ModuleSwitchTests(Base):
    def switch(self, key, on):
        data = {"tab": "modules", "key": key}
        if on:
            data["enabled"] = "1"
        return self.client.post("/settings/app/", data, follow=True)

    def test_master_turns_a_module_off_and_on(self):
        master = self.make_master()
        self.client.force_login(master)
        self.assertContains(self.client.get("/settings/app/?tab=modules"), 'id="mod-harvests"')
        self.assertContains(self.switch("harvests", False), "now off")
        self.assertEqual(self.client.get("/m/harvests/").status_code, 200)  # the master still opens it
        self.client.force_login(self.writer)
        for url in ("/m/harvests/", "/m/harvests/add/", "/admin/estate/harvest/"):
            resp = self.client.get(url)
            self.assertEqual(resp.status_code, 403, url)
        self.assertContains(self.client.get("/m/harvests/"), "turned off", status_code=403)
        page = self.client.get("/")
        self.assertContains(page, 'id="modules-off"')
        self.assertContains(page, '"harvests"')
        # an administrator can't switch it back
        self.client.force_login(self.admin)
        self.switch("harvests", True)
        self.assertEqual(self.client.get("/m/harvests/").status_code, 403)
        self.client.force_login(master)
        self.assertContains(self.switch("harvests", True), "on again")
        self.client.force_login(self.writer)
        self.assertEqual(self.client.get("/m/harvests/").status_code, 200)
        self.assertNotContains(self.client.get("/"), 'id="modules-off"')

    def test_the_longest_address_decides(self):
        from . import modules

        self.assertEqual(modules.module_for("/m/attendance/daily/"), "attendance-daily")
        self.assertEqual(modules.module_for("/m/attendance/calendar/"), "attendance")
        self.assertEqual(modules.module_for("/m/payroll/generate/"), "payroll-generate")
        self.assertEqual(modules.module_for("/m/payroll/7/payslip/"), "salary-payments")
        self.assertEqual(modules.module_for("/m/units/"), "lists")
        self.assertIsNone(modules.module_for("/"))
        self.assertIsNone(modules.module_for("/settings/app/"))
        ModuleSetting.objects.create(key="attendance", enabled=False)
        self.client.force_login(self.writer)
        self.assertEqual(self.client.get("/m/attendance/calendar/").status_code, 403)
        self.assertEqual(self.client.get("/m/attendance/daily/").status_code, 200)

    def test_no_add_new_for_a_module_that_is_off(self):
        self.client.force_login(self.admin)
        self.assertContains(self.client.get("/m/harvests/add/"), "/m/blocks/add/?popup=1")
        ModuleSetting.objects.create(key="blocks", enabled=False)
        self.assertNotContains(self.client.get("/m/harvests/add/"), "/m/blocks/add/?popup=1")

    def test_leaving_demo_mode_always_works(self):
        ModuleSetting.objects.create(key="demo", enabled=False)
        self.client.force_login(self.writer)
        self.assertEqual(self.client.get("/settings/demo/").status_code, 403)
        self.assertEqual(self.client.post("/settings/demo/", {"action": "disable"}).status_code, 302)


# ---------------------------------------------------------------------------
# App Settings > Backup & restore (master login only)
# ---------------------------------------------------------------------------
class BackupTests(Base):
    def setUp(self):
        super().setUp()
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)
        self.master = self.make_master()
        self.set_app(backup_dir=str(self.dir), install_id="K7QMA-2XF4R")

    def test_only_the_master(self):
        self.client.force_login(self.admin)
        self.client.post("/settings/app/", {"tab": "backup", "action": "backup_now"})
        self.assertFalse(any(self.dir.rglob("pms_backup_*")))
        self.client.force_login(self.master)
        self.assertContains(self.client.get("/settings/app/?tab=backup"), "Back up now")

    def test_monthly_and_yearly_backups(self):
        from . import backups

        made = backups.run_due_backups()
        self.assertEqual(sorted(m["kind"] for m in made), ["monthly", "yearly"])
        self.assertEqual(backups.run_due_backups(), [])  # not twice in the same month
        stamp = timezone.localtime().strftime("%Y-%m")
        self.assertTrue(any((self.dir / "monthly").glob(f"pms_backup_{stamp}.*")))

    def test_restore_needs_confirmation_and_a_known_file(self):
        self.client.force_login(self.master)
        resp = self.client.post(
            "/settings/app/", {"tab": "backup", "action": "restore", "file": "manual/x"}, follow=True
        )
        self.assertContains(resp, "Please confirm the restore")
        resp = self.client.post(
            "/settings/app/", {"tab": "backup", "action": "restore", "file": "../x.json", "confirm": "yes"}, follow=True
        )
        self.assertContains(resp, "Unknown backup file")

    def test_delete_backups(self):
        from . import backups

        names = []
        for _ in range(2):
            names.append(backups.make_backup("manual")["file"])
            time.sleep(1.1)  # one name a second
        self.client.force_login(self.admin)  # not the master: nothing deleted
        self.client.post("/settings/app/", {"tab": "backup", "action": "delete", "file": names, "confirm": "yes"})
        self.assertTrue(all((self.dir / n).is_file() for n in names))
        self.client.force_login(self.master)
        page = self.client.get("/settings/app/?tab=backup")
        self.assertContains(page, "data-bk-delete=", count=2)
        resp = self.client.post("/settings/app/", {"tab": "backup", "action": "delete", "file": names[0]}, follow=True)
        self.assertContains(resp, "Choose the backups to delete and confirm")  # not confirmed
        self.assertTrue((self.dir / names[0]).is_file())
        data = {"tab": "backup", "action": "delete", "file": [names[0], "../../etc/passwd"], "confirm": "yes"}
        resp = self.client.post("/settings/app/", data, follow=True)
        self.assertContains(resp, "1 backup(s) deleted.")
        self.assertContains(resp, "Not deleted: ../../etc/passwd")
        self.assertFalse((self.dir / names[0]).exists())
        self.assertTrue((self.dir / names[1]).is_file())

    def test_back_up_to_this_device(self):
        self.client.force_login(self.admin)
        self.assertNotEqual(self.client.post("/settings/app/backups/device/").status_code, 200)
        self.client.force_login(self.master)
        page = self.client.get("/settings/app/?tab=backup")
        self.assertContains(page, "Back up to this device")
        self.assertContains(page, "Restore from a file on this device")
        resp = self.client.post("/settings/app/backups/device/")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("attachment", resp["Content-Disposition"])
        body = b"".join(resp.streaming_content)
        self.assertTrue(body.startswith(b"PGDMP") or body.lstrip().startswith(b"["))
        kept = resp["X-Backup-Kept"]  # also kept on the server, as a "Back up now" backup
        self.assertTrue(kept.startswith("manual/pms_backup_"))
        self.assertTrue((self.dir / kept).is_file())
        self.assertEqual(self.client.get("/settings/app/backups/device/").status_code, 405)

    def test_back_up_to_this_device_when_the_server_folder_cant_be_used(self):
        blocker = self.dir / "a-file"
        blocker.write_text("x")
        self.set_app(backup_dir=str(blocker / "sub"))  # no folder can be made inside a file
        self.client.force_login(self.master)
        resp = self.client.post("/settings/app/backups/device/")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp["X-Backup-Kept"], "")
        self.assertIn("Not%20kept%20on%20the%20server", resp["X-Backup-Warning"])
        self.assertTrue(b"".join(resp.streaming_content))

    def test_upload_a_backup_from_a_device(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        self.client.force_login(self.master)

        def upload(name, content):
            data = {"tab": "backup", "action": "upload", "backup_file": SimpleUploadedFile(name, content)}
            return self.client.post("/settings/app/", data, follow=True)

        resp = upload("my backup.json", b'[{"model": "estate.block", "pk": 1, "fields": {}}]')
        self.assertContains(resp, "Uploaded as uploaded/pms_backup_")
        self.assertContains(resp, "From a device")
        self.assertEqual(len(list((self.dir / "uploaded").glob("pms_backup_*.json"))), 1)
        self.assertContains(upload("notes.json", b"hello"), "not a backup file")
        # told from the contents, not the name
        upload("renamed.json", b"PGDMP\x01\x0e\x00")
        self.assertEqual(len(list((self.dir / "uploaded").glob("pms_backup_*.dump"))), 1)

    def test_choose_the_backup_folder(self):
        (self.dir / "Drive").mkdir()
        (self.dir / ".hidden").mkdir()
        (self.dir / "file.txt").write_text("x")
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get("/settings/app/backups/folders/").status_code, 302)
        self.client.force_login(self.master)
        data = self.client.get("/settings/app/backups/folders/", {"path": str(self.dir)}).json()
        self.assertEqual([f["name"] for f in data["folders"]], ["Drive"])
        self.assertEqual(Path(data["path"]), self.dir.resolve())
        self.assertEqual(Path(data["folders"][0]["path"]), self.dir.resolve() / "Drive")
        self.assertTrue(data["writable"])
        self.assertEqual(Path(data["parent"]), self.dir.resolve().parent)
        # nothing typed: the backup folder in use
        self.assertEqual(Path(self.client.get("/settings/app/backups/folders/").json()["path"]), self.dir.resolve())


class BackupRestoreTests(TransactionTestCase):
    """A real restore (pg_restore replaces the tables), so the data must really be saved: not in a test
    transaction. The starting data (themes, labels ...) is put back after the test."""

    serialized_rollback = True

    def setUp(self):
        User = get_user_model()
        self.admin = User.objects.create_superuser("admin", "admin@example.com", "pw")
        self.writer = User.objects.create_user("writer", password="pw")
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)
        self.master = Base.make_master(self)
        AppSettings.load()
        self.set_app(backup_dir=str(self.dir), install_id="K7QMA-2XF4R")

    set_app = Base.set_app

    def test_back_up_download_and_restore(self):
        from estate.models import Block

        Block.objects.create(name="Before", area_acres=1, plant_count=0)
        self.client.force_login(self.master)
        self.client.post("/settings/app/", {"tab": "backup", "action": "backup_now"})
        files = list((self.dir / "manual").glob("pms_backup_*"))
        self.assertEqual(len(files), 1)
        rel = f"manual/{files[0].name}"
        resp = self.client.get(f"/settings/app/backups/download/?file={rel}")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(self.client.get("/settings/app/backups/download/?file=../../etc/passwd").status_code, 404)
        # changes after the backup ...
        Block.objects.create(name="After", area_acres=1, plant_count=0)
        self.writer.delete()
        self.set_app(estate_name="Changed later", sub_valid_until=dt.date(2030, 1, 1), primary_color="#123456")
        SubscriptionLog.objects.create(source="master", new_date=dt.date(2030, 1, 1), note="kept")
        # ... are undone, except the master login, subscription, theme and backup settings
        resp = self.client.post(
            "/settings/app/", {"tab": "backup", "action": "restore", "file": rel, "confirm": "yes"}, follow=True
        )
        self.assertContains(resp, "Database restored")
        self.assertEqual(list(Block.objects.values_list("name", flat=True)), ["Before"])
        self.assertTrue(get_user_model().objects.filter(username="writer").exists())
        app = AppSettings.load()
        self.assertNotEqual(app.estate_name, "Changed later")
        self.assertEqual(
            (app.sub_valid_until, app.primary_color, app.install_id, app.backup_dir),
            (dt.date(2030, 1, 1), "#123456", "K7QMA-2XF4R", str(self.dir)),
        )
        self.assertTrue(SubscriptionLog.objects.filter(note="kept").exists())
        self.assertTrue(MasterAccount.objects.filter(user__username=self.master.username).exists())
        self.assertTrue(any((self.dir / "before-restore").glob("pms_backup_*")))
        # the master is still logged in
        self.assertEqual(self.client.get("/settings/app/?tab=backup").status_code, 200)


# ---------------------------------------------------------------------------
# App Settings > Database: another PostgreSQL database for the real data
# ---------------------------------------------------------------------------
import unittest  # noqa: E402
import uuid  # noqa: E402

from config import dbswitch  # noqa: E402

from . import dbtarget  # noqa: E402

POSTGRES = settings.DATABASES["default"]["ENGINE"].endswith("postgresql")


def _admin_conn():
    import psycopg

    env = settings.DB_ENV
    return psycopg.connect(
        dbname="postgres",
        user=env["USER"],
        password=env["PASSWORD"],
        host=env["HOST"],
        port=env["PORT"],
        autocommit=True,
    )


@unittest.skipUnless(POSTGRES, "needs PostgreSQL")
class DatabaseSwitchTests(Base):
    def setUp(self):
        super().setUp()
        # the page opens its own connection to the other database while the test runs
        cls, before = type(self), type(self).databases
        cls.databases = {*before, dbtarget.ALIAS}
        self.addCleanup(setattr, cls, "databases", before)
        self.dir = tempfile.mkdtemp()
        self.name = f"pms_switch_{uuid.uuid4().hex[:8]}"
        with _admin_conn() as c:
            c.execute(f'create database "{self.name}"')
        self.addCleanup(self._drop)
        AppSettings.objects.filter(pk=AppSettings.load().pk).update(estate_name="Kumbalamthanam Estate")
        self.settings_ctx = override_settings(DB_SWITCH_DIR=self.dir)
        self.settings_ctx.enable()
        self.addCleanup(self.settings_ctx.disable)
        self.client.force_login(self.make_master())

    def _drop(self):
        with _admin_conn() as c:
            c.execute(f'drop database if exists "{self.name}" with (force)')

    def post(self, **data):
        return self.client.post("/settings/app/", {"tab": "database", **data}, follow=True)

    def test_test_switch_and_back(self):
        page = self.client.get("/settings/app/?tab=database")
        self.assertContains(page, "Use another database")
        self.assertContains(page, settings.DB_ENV["NAME"])
        # a wrong password: told why, nothing saved
        r = self.post(action="db_test", NAME=self.name, PASSWORD="wrong-password")
        self.assertContains(r, "Could not connect")
        self.assertIsNone(dbswitch.load(self.dir))
        # empty boxes = .env values; the new database is empty
        r = self.post(action="db_test", NAME=self.name)
        self.assertContains(r, "It is empty")
        r = self.post(action="db_switch", NAME=self.name)
        self.assertContains(r, "Switched to")
        saved = dbswitch.load(self.dir)
        self.assertEqual((saved["NAME"], saved["PASSWORD"]), (self.name, settings.DB_ENV["PASSWORD"]))
        self.assertContains(r, "Restart the app to use it")
        # the new database has the tables, this estate's settings and the administrator (same password)
        cfg = {**saved}
        info = dbtarget.inspect(cfg)
        self.assertTrue(info["has_tables"])
        with dbswitch.connect(cfg) as c:
            name = c.execute("select estate_name from core_appsettings").fetchone()[0]
            user = c.execute("select username, password, is_superuser from auth_user").fetchall()
            masters = c.execute("select count(*) from core_masteraccount").fetchone()[0]
            employees = c.execute("select count(*) from estate_employee").fetchone()[0]
            labels = c.execute("select count(*) from core_label").fetchone()[0]
        self.assertEqual(name, "Kumbalamthanam Estate")
        master = MasterAccount.objects.select_related("user").first().user
        self.assertEqual(
            sorted(user),
            [(master.username, master.password, True)],  # only the master login switches: it is copied in
        )
        self.assertEqual(employees, 0)
        self.assertGreater(labels, 0)
        self.assertEqual(masters, 1)
        # a second switch to it: it already has tables, nothing is copied again
        r = self.post(action="db_test", NAME=self.name)
        self.assertContains(r, "It already has the app")
        # back to .env
        r = self.post(action="db_env")
        self.assertContains(r, "Back to the database in .env")
        self.assertIsNone(dbswitch.load(self.dir))

    def test_start_up_falls_back_to_env_when_unreachable(self):
        ok, error = dbswitch.check(
            {"NAME": self.name, "USER": "nobody", "PASSWORD": "x", "HOST": "127.0.0.1", "PORT": "1"}
        )
        self.assertFalse(ok)
        self.assertTrue(error)
        self.assertTrue(dbswitch.check({**settings.DB_ENV, "NAME": self.name})[0])


class DatabaseRestartNoteTests(Base):
    """Works on SQLite too: only the file and the messages, no second database."""

    def setUp(self):
        super().setUp()
        self.dir = tempfile.mkdtemp()
        ctx = override_settings(DB_SWITCH_DIR=self.dir)
        ctx.enable()
        self.addCleanup(ctx.disable)
        self.client.force_login(self.make_master())

    def test_pending_warning_hidden_while_the_app_restarts_itself(self):
        from unittest import mock

        dbswitch.save(self.dir, {"NAME": "other_db"})
        page = self.client.get("/settings/app/?tab=database")
        self.assertContains(page, "Restart the app to use it")
        with mock.patch("core.restart.schedule", return_value=True):
            r = self.client.post("/settings/app/", {"tab": "database", "action": "db_env"})
        self.assertIn("restarting=1", r["Location"])
        self.assertIsNone(dbswitch.load(self.dir))
        dbswitch.save(self.dir, {"NAME": "other_db"})  # as if the restart has not happened yet
        page = self.client.get(r["Location"])
        self.assertContains(page, "The app restarts in a moment")
        self.assertNotContains(page, "Restart the app to use it")
