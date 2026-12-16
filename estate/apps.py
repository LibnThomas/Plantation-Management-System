from django.apps import AppConfig


class EstateConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "estate"

    def ready(self):
        from . import notifications

        notifications.connect()  # "as soon as an entry is added" notifications; "Season over" ends on a new entry
        if notifications.serving():  # the scheduled notifications are checked every minute while PMS runs
            notifications.ensure_running()
