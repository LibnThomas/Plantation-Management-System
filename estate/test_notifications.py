"""Harvest round filters, the dashboard's harvest views, and push notifications."""

import base64
import datetime as dt
import json
import os
from decimal import Decimal as D
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from core import push
from core.master import master_user
from core.models import PushDevice

from . import models as m
from . import notifications as notes


def lookup(model, **kw):
    return model.objects.filter(**kw).order_by("sort_order", "id").first()


class HarvestRoundTests(TestCase):
    def setUp(self):
        self.client.force_login(get_user_model().objects.create_superuser("admin", "admin@example.com", "pw"))
        self.crop = m.Product.objects.create(name="Test round crop")
        day = dt.date(2026, 12, 1)
        self.h = [
            m.Harvest.objects.create(product=self.crop, date=day, quantity=D(q), harvest_round=r)
            for q, r in ((300, "Round 1"), (20, "round 1"), (150, "2"), (80, "R-3"))
        ]

    def test_same_round_however_typed(self):
        self.assertEqual([m.round_key(x) for x in ("Round 3", "round 3", "R-3", "3", " Early ")], ["3"] * 4 + ["early"])
        self.assertEqual(
            [(k, label) for k, label, _s in m.harvest_rounds()], [("1", "Round 1"), ("2", "Round 2"), ("3", "Round 3")]
        )

    def test_harvest_list_filter(self):
        page = self.client.get("/m/harvests/", {"round": "1"})
        self.assertEqual(page.context["count"], 2)
        self.assertIn(
            ("1", "Round 1"), next(w for w in page.context["filter_widgets"] if w["name"] == "round")["options"]
        )
        self.assertEqual(self.client.get("/m/harvests/", {"round": ""}).context["count"], 4)

    def test_processing_list_filter_through_the_harvest_used(self):
        process = lookup(m.ProcessType)
        b1 = m.ProcessingBatch.objects.create(
            product=self.crop, process_type=process, input_quantity=D(320), output_quantity=D(70)
        )
        b1.allocate([self.h[0].pk, self.h[1].pk])
        b2 = m.ProcessingBatch.objects.create(
            product=self.crop, process_type=process, input_quantity=D(150), output_quantity=D(30)
        )
        b2.allocate([self.h[2].pk])
        page = self.client.get("/m/processing/", {"round": "1"})
        self.assertEqual([r["obj"].pk for r in page.context["rows"]], [b1.pk])
        self.assertEqual(
            page.context["total_cells"][[c["name"] for c in page.context["columns"]].index("input_quantity")], D(320)
        )
        self.assertEqual(self.client.get("/m/processing/", {"round": "2"}).context["count"], 1)

    def test_dashboard_harvest_views(self):
        for h in self.h:  # this crop season
            h.date = timezone.localdate()
            h.save()
        page = self.client.get("/")
        views = page.context["charts"]["prod_views"]
        self.assertEqual(set(views), {"round", "week", "month", "year"})
        self.assertEqual(views["round"]["labels"], ["Round 1", "Round 2", "Round 3"])
        self.assertEqual(views["round"]["series"][0]["data"], [320.0, 150.0, 80.0])
        self.assertEqual(len(views["week"]["labels"]), 10)  # the last 10 weeks
        self.assertContains(page, 'name="prodView"', count=4)


class NotificationTests(TestCase):
    def setUp(self):
        self.master = master_user()
        self.client.force_login(self.master)
        self.job = m.JobType.objects.create(name="Test picking", default_daily_wage=D(940))
        self.plot = m.Block.objects.create(name="Kumbalamthanam", area_acres=1, plant_count=0)
        self.rule = m.NotificationRule.objects.get(key="labour-count")
        self.rule.enabled = True
        self.rule.save()

    def count(self, day, workers, block=None, leader=None):
        g = m.GroupWorkEntry(
            date=day,
            job_type=self.job,
            block=block or self.plot,
            gang_leader=leader,
            workers_count=D(workers),
            wage_per_worker=D(940),
        )
        g.wage_auto = False
        g.save()
        return g

    def test_ready_made_notifications_start_switched_off(self):
        keys = dict(m.NotificationRule.objects.values_list("key", "enabled"))
        self.assertEqual(keys, {"attendance": False, "labour-count": True, "harvest": False, "field-work-due": False})

    def test_labour_count_in_season(self):
        mon, sat = dt.date(2026, 12, 14), dt.date(2026, 12, 12)
        self.assertEqual(notes.last_working_day(self.rule, mon), sat)  # Sunday is not a working day
        self.assertIsNone(notes.evaluate(self.rule, mon))  # nothing on Saturday: out of season, quiet
        leader = m.GangLeader.objects.create(name="Raju")
        self.count(sat, 24, leader=leader)
        self.count(sat, 10)
        records = notes.evaluate(self.rule, mon)
        self.assertEqual(len(records), 2)
        title, body = notes.message(self.rule, records, mon)
        self.assertEqual(title, "Daily Labour Count not entered")
        self.assertEqual(
            body, "No Daily Labour Count for 14/12/26. Last on 12/12/26: 34 workers, Test picking, Kumbalamthanam."
        )
        self.count(mon, 30)  # entered today: nothing to tell
        self.assertIsNone(notes.evaluate(self.rule, mon))

    def test_season_over(self):
        sat, mon = dt.date(2026, 12, 12), dt.date(2026, 12, 14)
        self.count(sat, 24)
        token = notes.season_token(self.rule)
        self.assertEqual(self.client.post(f"/settings/notifications/season/{token}/").status_code, 200)
        self.rule.refresh_from_db()
        self.assertTrue(self.rule.paused)
        self.assertIsNone(notes.evaluate(self.rule, mon))
        self.assertEqual(self.client.post("/settings/notifications/season/bad-token/").status_code, 400)
        self.count(mon, 20)  # the next entry: the reminders work again
        self.rule.refresh_from_db()
        self.assertFalse(self.rule.paused)

    def test_attendance_missing_and_field_work_due(self):
        att = m.NotificationRule.objects.get(key="attendance")
        today = dt.date(2026, 12, 16)
        self.assertEqual(notes.evaluate(att, today), [])
        self.assertIn("16/12/26", notes.message(att, [], today)[1])
        emp = m.Employee.objects.create(full_name="Ravi", job_type=self.job, employment_type=lookup(m.EmploymentType))
        m.Attendance.objects.create(employee=emp, date=today, status=lookup(m.AttendanceStatus, pay_fraction=1))
        self.assertIsNone(notes.evaluate(att, today))
        due = m.NotificationRule.objects.get(key="field-work-due")
        self.assertIsNone(notes.evaluate(due, today))
        op = m.FieldOperation.objects.create(
            date=dt.date(2026, 11, 16), operation_type=lookup(m.OperationType), block=self.plot, next_due_date=today
        )
        records = notes.evaluate(due, today)
        self.assertEqual([r.pk for r in records], [op.pk])
        self.assertIn("Kumbalamthanam, due on 16/12/26", notes.message(due, records, today)[1])

    def test_check_sends_once_a_day_after_its_time(self):
        sat = dt.date(2026, 12, 12)
        self.count(sat, 24)
        before = timezone.make_aware(dt.datetime(2026, 12, 14, 17, 59))
        after = timezone.make_aware(dt.datetime(2026, 12, 14, 18, 1))
        with mock.patch.object(push, "send", return_value=2) as send:
            self.assertEqual(notes.check(before), 0)
            self.assertEqual(notes.check(after), 1)
            self.assertEqual(notes.check(after), 0)  # not twice the same day
            send.assert_called_once()
            users, title, body, url = send.call_args.args
            self.assertEqual(list(users), [self.master])
            self.assertEqual(url, "/m/group-work/add/")
            self.assertEqual(send.call_args.kwargs["actions"][0]["action"], "season")
        sent = m.NotificationSent.objects.get()
        self.assertEqual((sent.key, sent.devices), (f"{self.rule.pk}:2026-12-14", 2))
        self.rule.enabled = False
        self.rule.save()
        m.NotificationSent.objects.all().delete()
        with mock.patch.object(push, "send", return_value=1) as send:
            self.assertEqual(notes.check(after), 0)
            send.assert_not_called()

    def test_new_entry_notification(self):
        rule = m.NotificationRule.objects.create(
            name="New harvest",
            module="harvests",
            trigger="new",
            weekdays=m.ALL_WEEK,
            recipients="master",
            title="Harvest {Product}",
            message="{Quantity (raw)} kg on {Date} ({count})",
            enabled=True,
        )
        crop = m.Product.objects.create(name="Test new crop")
        with self.captureOnCommitCallbacks() as callbacks:
            h = m.Harvest.objects.create(product=crop, date=timezone.localdate(), quantity=D(433))
        self.assertEqual(len(callbacks), 1)
        notes._pending.items = None
        with mock.patch.object(push, "send", return_value=1) as send:
            notes._send_new({"harvests": [h.pk]})
        title, body = send.call_args.args[1:3]
        self.assertEqual(title, "Harvest Test new crop")
        self.assertEqual(body, f"433 kg on {h.date:%d/%m/%y} (1)")
        self.assertTrue(m.NotificationSent.objects.filter(rule=rule, key__contains=":new:").exists())

    def test_rule_pages_master_only_and_form(self):
        admin = get_user_model().objects.create_superuser("admin", "admin@example.com", "pw")
        self.client.force_login(admin)
        self.assertEqual(self.client.get("/settings/notifications/rules/add/").status_code, 302)
        self.assertNotContains(self.client.get("/settings/app/"), "tab=notifications")
        self.assertContains(self.client.get("/settings/notifications/"), "Turn on notifications on this device")
        self.client.force_login(self.master)
        self.assertContains(self.client.get("/settings/app/?tab=notifications"), "Daily Labour Count not entered")
        data = {
            "name": "Spraying done",
            "module": "field-operations",
            "trigger": "due",
            "time": "07:30",
            "weekdays": ["0", "2", "4"],
            "recipients": "users",
            "users": [admin.pk],
            "block": self.plot.pk,
            "title": "Due",
            "message": "{count} due",
            "enabled": "on",
        }
        resp = self.client.post("/settings/notifications/rules/add/", data)
        self.assertEqual(resp.status_code, 302)
        rule = m.NotificationRule.objects.get(name="Spraying done")
        self.assertEqual(
            (rule.weekdays, rule.days, rule.enabled, list(rule.users.all())), ("0,2,4", [0, 2, 4], True, [admin])
        )
        every_day = {**data, "name": "Every day", "weekdays": [str(d) for d in range(7)]}
        self.assertEqual(self.client.post("/settings/notifications/rules/add/", every_day).status_code, 302)
        self.assertEqual(m.NotificationRule.objects.get(name="Every day").weekdays, "0,1,2,3,4,5,6")
        none = {**data, "name": "No days", "weekdays": []}
        self.assertContains(self.client.post("/settings/notifications/rules/add/", none), "Choose at least one day")
        bad = {**data, "name": "Bad", "module": "harvests"}  # no due date in harvests
        self.assertContains(self.client.post("/settings/notifications/rules/add/", bad), "Only Fertilizer")
        bad = {**data, "name": "Bad", "module": "sales", "trigger": "missing"}  # sales have no plot
        self.assertContains(self.client.post("/settings/notifications/rules/add/", bad), "This module has no plot")
        page = self.client.get(f"/settings/notifications/rules/{self.rule.pk}/test/")
        self.assertContains(page, "Daily Labour Count not entered")
        self.client.post(f"/settings/notifications/rules/{rule.pk}/delete/")
        self.assertFalse(m.NotificationRule.objects.filter(pk=rule.pk).exists())


def _subscription():
    """A browser-like push subscription (real keys, made-up endpoint)."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    key = ec.generate_private_key(ec.SECP256R1()).public_key()
    raw = key.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    b64 = lambda b: base64.urlsafe_b64encode(b).rstrip(b"=").decode()  # noqa: E731
    return {"endpoint": "https://push.example.com/send/abc", "keys": {"p256dh": b64(raw), "auth": b64(os.urandom(16))}}


class PushDeviceTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user("worker", password="pw")
        self.client.force_login(self.user)

    def test_turn_on_and_off_on_a_device(self):
        sub = _subscription()
        resp = self.client.post(
            "/settings/notifications/subscribe/",
            json.dumps({"subscription": sub}),
            content_type="application/json",
            HTTP_USER_AGENT="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) Chrome/131.0 Safari/537.36",
        )
        self.assertEqual(resp.status_code, 200)
        device = PushDevice.objects.get()
        self.assertEqual((device.user, device.label), (self.user, "Chrome - Mac"))
        bad = self.client.post(
            "/settings/notifications/subscribe/", json.dumps({"subscription": {}}), content_type="application/json"
        )
        self.assertEqual(bad.status_code, 400)
        self.client.post(
            "/settings/notifications/unsubscribe/",
            json.dumps({"endpoint": sub["endpoint"]}),
            content_type="application/json",
            HTTP_ACCEPT="application/json",
        )
        self.assertFalse(PushDevice.objects.exists())

    def test_service_worker_shows_notifications(self):
        sw = self.client.get("/sw.js").content.decode()
        self.assertIn('addEventListener("push"', sw)
        self.assertIn('event.action === "season"', sw)

    @mock.patch("pywebpush.requests.post")
    def test_send_encrypts_signs_and_drops_gone_devices(self, post):
        _private, public = push.keys()
        self.assertEqual(push.keys()[1], public)  # made once
        device = push.save_device(self.user, _subscription(), "Chrome - Mac")
        post.return_value = mock.Mock(status_code=201, text="")
        self.assertEqual(push.send([self.user], "Title", "Body", "/m/harvests/"), 1)
        headers = post.call_args.kwargs["headers"]
        self.assertTrue(headers["Authorization"].startswith("vapid t="))
        self.assertEqual(headers["Content-Encoding"], "aes128gcm")
        device.refresh_from_db()
        self.assertIsNotNone(device.last_sent_at)
        post.return_value = mock.Mock(status_code=410, text="gone")  # the browser dropped it
        self.assertEqual(push.send([self.user], "Title", "Body"), 0)
        self.assertFalse(PushDevice.objects.exists())
