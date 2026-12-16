"""Ready-made notifications (App Settings > Notifications), all switched off: the master login decides."""

import datetime as dt

from django.db import migrations

READY = [
    {
        "key": "attendance",
        "name": "Attendance not marked",
        "module": "attendance",
        "trigger": "missing",
        "time": dt.time(10, 30),
        "title": "Attendance not marked",
        "message": "No attendance marked for {today} yet.",
    },
    {
        "key": "labour-count",
        "name": "Daily Labour Count not entered",
        "module": "group-work",
        "trigger": "season",
        "time": dt.time(18, 0),
        "title": "Daily Labour Count not entered",
        "message": "No Daily Labour Count for {today}. Last on {Date}: {Total no. of workers} workers, "
        "{Work type}, {Block / Plot}.",
    },
    {
        "key": "harvest",
        "name": "Harvest not entered",
        "module": "harvests",
        "trigger": "season",
        "time": dt.time(18, 30),
        "title": "Harvest not entered",
        "message": "No harvest entered for {today}. Last on {Date}: {Product} {Quantity (raw)}, {Block / Plot}.",
    },
    {
        "key": "field-work-due",
        "name": "Fertilizer / field work due",
        "module": "field-operations",
        "trigger": "due",
        "time": dt.time(8, 0),
        "title": "Fertilizer / field work due",
        "message": "{count} due: {Operation} - {Block / Plot}, due on {Next due date}.",
    },
]


def add(apps, schema_editor):
    Rule = apps.get_model("estate", "NotificationRule")
    db = schema_editor.connection.alias
    for item in READY:
        if not Rule.objects.using(db).filter(key=item["key"]).exists():
            Rule.objects.using(db).create(enabled=False, recipients="master", weekdays="0,1,2,3,4,5", **item)


class Migration(migrations.Migration):
    dependencies = [("estate", "0033_notifications")]

    operations = [migrations.RunPython(add, migrations.RunPython.noop)]
