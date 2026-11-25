from django.apps import AppConfig
from django.db.models.signals import post_migrate


def _sync_labels(sender, using="default", **kwargs):
    if using != "default":
        return
    from .i18n import sync_labels

    sync_labels()


def _watch_database_choice(sender, **kwargs):
    from django.conf import settings

    from config import dbswitch

    sender.watch_dir(settings.DB_SWITCH_DIR, dbswitch.FILE_NAME)


class CoreConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "core"
    verbose_name = "Core (settings, labels, languages, demo)"

    def ready(self):
        from django.apps import apps

        from . import audit
        from .models import AppSettings

        post_migrate.connect(_sync_labels, sender=self, dispatch_uid="pms_sync_labels")
        # `runserver` restarts by itself when App Settings > Database switches the database
        from django.utils.autoreload import autoreload_started

        autoreload_started.connect(_watch_database_choice, dispatch_uid="pms_watch_db_choice")
        audit.connect([*apps.get_app_config("estate").get_models(), AppSettings])
