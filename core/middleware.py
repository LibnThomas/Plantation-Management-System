import time

from django.contrib import messages
from django.contrib.auth import logout
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import translation
from django.utils.http import url_has_allowed_host_and_scheme

from . import appsettings, audit, i18n, subscription
from .dbrouter import DEFAULT_DB, DEMO_DB, reset_active_db, set_active_db
from .master import is_master

DEMO_SESSION_KEY = "pms_demo"
LANG_SESSION_KEY = "pms_lang"
ACTIVITY_SESSION_KEY = "pms_last_activity"


def user_preference(request):
    user = getattr(request, "user", None)
    if user is not None and user.is_authenticated:
        return getattr(user, "pms_preference", None)
    return None


class PMSMiddleware:
    """Activates the user's language, the App Settings and the data set (real or demo) for this request."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        pref = user_preference(request)
        lang = pref.language if pref else request.session.get(LANG_SESSION_KEY, "en")
        if lang not in i18n.LANG_CODES:
            lang = "en"
        translation.activate(lang)
        request.LANGUAGE_CODE = lang
        request.text_size = pref.text_size if pref else 100
        i18n.refresh()
        request.app_settings = appsettings.load()

        request.demo_mode = bool(request.session.get(DEMO_SESSION_KEY))
        token = set_active_db(DEMO_DB if request.demo_mode else DEFAULT_DB)
        user_token = audit.set_user(getattr(request, "user", None))
        try:
            response = self.get_response(request)
        finally:
            audit.reset_user(user_token)
            reset_active_db(token)
        response.headers.setdefault("Content-Language", lang)
        return response


class AccessMiddleware:
    """
    Subscription and session rules (runs after the message middleware):
    - logs a user out after the inactivity time set in App Settings,
    - after the expiry date and the cool-off days (core/subscription.py) the app is locked: pages,
      reports, lists, exports and printing still open, but nothing can be saved until the
      subscription is renewed with a renewal code. The master login is never locked.
    """

    # POSTs that keep working while the app is locked (App Settings only for renewing: see below)
    ALWAYS_ALLOWED = ("login", "logout", "password_change", "core:set_language", "core:text_size", "core:renew")

    def __init__(self, get_response):
        self.get_response = get_response
        self._allowed = None

    def allowed_paths(self):
        if self._allowed is None:
            self._allowed = {reverse(name) for name in self.ALWAYS_ALLOWED}
        return self._allowed

    def allowed_while_locked(self, request):
        if request.path in self.allowed_paths():
            return True
        # App Settings > Subscription: pasting a renewal code
        return request.path == reverse("core:app_settings") and request.POST.get("tab") == "subscription"

    def __call__(self, request):
        app = request.app_settings
        self._install_id(app)
        request.subscription = subscription.state(app)
        user = request.user
        request.is_master = is_master(user)

        if user.is_authenticated and app.session_timeout_minutes:
            now, last = time.time(), request.session.get(ACTIVITY_SESSION_KEY)
            if last and now - last > app.session_timeout_minutes * 60:
                logout(request)
                messages.info(request, i18n.ui("You were logged out after a period of inactivity."))
                return redirect(f"{reverse('login')}?next={request.path}")
            if not last or now - last > 60:  # no session write on every request
                request.session[ACTIVITY_SESSION_KEY] = now

        if (
            request.subscription["status"] == "locked"
            and request.method == "POST"
            and not request.is_master
            and not self.allowed_while_locked(request)
        ):
            messages.error(
                request,
                i18n.ui(
                    "The subscription has expired and the app is locked: you can still view, export and print, "
                    "but nothing can be saved until it is renewed."
                ),
            )
            back = request.META.get("HTTP_REFERER") or "/"
            if not url_has_allowed_host_and_scheme(back, allowed_hosts={request.get_host()}):
                back = "/"
            return redirect(back)
        return self.get_response(request)

    @staticmethod
    def _install_id(app):
        """Every installation gets its Installation ID (for renewal codes) on its first request."""
        if app.install_id or not app.pk:
            return
        from .renewal_codes import new_install_id

        app.install_id = new_install_id()
        type(app).objects.filter(pk=app.pk, install_id="").update(install_id=app.install_id)


class ScheduledBackupMiddleware:
    """Makes the monthly / yearly database backup when it is due (checked in the background)."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if not request.path.startswith("/static/"):
            from estate.notifications import ensure_running

            from .backups import maybe_run_scheduled

            maybe_run_scheduled()
            ensure_running()  # notifications: checked every minute in the background (started once)
        return response


class ModuleGateMiddleware:
    """Modules the master login turned off (core/modules.py) can't be opened by anybody else, even by typing
    the address. The master login still opens them."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        from . import modules

        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated and not getattr(request, "is_master", False):
            key = modules.module_for(request.path)
            # leaving demo mode always works, also when demo mode was just turned off
            leaving_demo = key == "demo" and request.method == "POST" and request.POST.get("action") == "disable"
            if key and key in modules.off_keys(request) and not leaving_demo:
                label = next((m["label"] for m in modules.all_modules() if m["key"] == key), key)
                return render(request, "core/module_off.html", {"module_label": label}, status=403)
        return self.get_response(request)
