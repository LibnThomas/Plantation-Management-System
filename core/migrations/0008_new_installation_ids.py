"""Renewal codes use 10-letter Installation IDs (like K7QMA-2XF4R): older 12-letter IDs get a new one."""

import re
import secrets

from django.db import migrations

ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"


def new_ids(apps, schema_editor):
    AppSettings = apps.get_model("core", "AppSettings")
    db = schema_editor.connection.alias
    for app in AppSettings.objects.using(db).all():
        if not re.fullmatch(r"[0-9A-HJKMNP-TV-Z]{5}-[0-9A-HJKMNP-TV-Z]{5}", app.install_id or ""):
            raw = "".join(secrets.choice(ALPHABET) for _ in range(10))
            AppSettings.objects.using(db).filter(pk=app.pk).update(install_id=f"{raw[:5]}-{raw[5:]}")


class Migration(migrations.Migration):
    dependencies = [("core", "0007_subscription_codes_master_backups")]

    operations = [migrations.RunPython(new_ids, migrations.RunPython.noop)]
