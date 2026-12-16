"""Notifications the master login sets up (App Settings > Notifications); checked and sent by
estate/notifications.py as push notifications (core/push.py)."""

import datetime as dt

from django.conf import settings
from django.db import models

from .masters import Block, JobType

TRIGGERS = [
    ("missing", "No entry today by the time set"),
    ("season", "No entry today, though there was one on the last working day (in season)"),
    ("due", "Due date reached (fertilizer / field work)"),
    ("new", "As soon as an entry is added"),
]
RECIPIENTS = [("master", "Master login"), ("admins", "Administrators"), ("users", "Chosen users")]
ALL_WEEK = "0,1,2,3,4,5,6"


class NotificationRule(models.Model):
    name = models.CharField("Name", max_length=120)
    module = models.CharField("Module", max_length=40)
    trigger = models.CharField("When", max_length=10, choices=TRIGGERS, default="missing")
    time = models.TimeField("Time", default=dt.time(10, 30), help_text="Checked from this time of the day")
    weekdays = models.CharField("Days", max_length=20, default="0,1,2,3,4,5")  # 0 = Monday
    block = models.ForeignKey(
        Block, verbose_name="Only this plot", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    job_type = models.ForeignKey(
        JobType, verbose_name="Only this work type", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    recipients = models.CharField("Send to", max_length=10, choices=RECIPIENTS, default="master")
    users = models.ManyToManyField(settings.AUTH_USER_MODEL, verbose_name="Users", blank=True, related_name="+")
    title = models.CharField("Title", max_length=150)
    message = models.TextField("Message")
    enabled = models.BooleanField("On", default=False)
    paused = models.BooleanField("Season over", default=False, help_text="Paused until the next entry is added")
    key = models.CharField(max_length=40, blank=True, editable=False)  # the ready-made notification it was
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name", "id"]
        verbose_name = "Notification"

    def __str__(self):
        return self.name

    @property
    def days(self):
        return [int(x) for x in self.weekdays.split(",") if x.strip().isdigit()]


class NotificationSent(models.Model):
    """One sent notification: a scheduled one at most once a day (key = rule:date)."""

    rule = models.ForeignKey(NotificationRule, on_delete=models.CASCADE, related_name="sent")
    key = models.CharField(max_length=80, unique=True)
    sent_at = models.DateTimeField(auto_now_add=True)
    devices = models.PositiveIntegerField(default=0)
    text = models.TextField(blank=True)

    class Meta:
        ordering = ["-sent_at"]

    def __str__(self):
        return f"{self.rule} - {self.key}"
