"""
Push notifications to the browsers where people turned them on (laptop, phone): they appear even when PMS
is closed. Uses the browsers' own free push services (Web Push with VAPID keys), no account needed.

- The keys are made the first time and kept in App Settings (not in .env; a restore keeps them).
- Each browser that turns notifications on is a PushDevice of its user (settings/notifications/).
- send(users, title, body, url) sends to all devices of those users; a device that the browser has
  dropped (unsubscribed, app removed) is deleted.
- Needs the pywebpush package; without it notifications are simply not sent.
- Browsers allow notifications only on https (e.g. through a Cloudflare tunnel) or on localhost.
"""

import base64
import json
import logging
import threading

from django.utils import timezone

from .dbrouter import DEFAULT_DB, use_db

logger = logging.getLogger(__name__)
_keys_lock = threading.Lock()


def available():
    try:
        import pywebpush  # noqa: F401
    except ImportError:
        return False
    return True


def _b64(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def keys():
    """(private key PEM, public key for the browser), made once and kept in App Settings."""
    from .models import AppSettings

    with _keys_lock, use_db(DEFAULT_DB):
        app = AppSettings.objects.only("push_private_key", "push_public_key").get_or_create(pk=1)[0]
        if app.push_private_key and app.push_public_key:
            return app.push_private_key, app.push_public_key
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import ec

        private = ec.generate_private_key(ec.SECP256R1())
        pem = private.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
        ).decode()
        public = _b64(
            private.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
        )
        AppSettings.objects.filter(pk=1).update(push_private_key=pem, push_public_key=public)
        return pem, public


def public_key():
    return keys()[1]


def _contact():
    """Who sends (push services want a mailto: or https: address)."""
    from . import appsettings

    email = (appsettings.current().email or "").strip()
    return f"mailto:{email}" if email else "mailto:admin@localhost"


def save_device(user, data, label=""):
    """The browser's subscription ({endpoint, keys: {p256dh, auth}}) for a user (moved to them if another
    login had it on the same browser)."""
    from .models import PushDevice

    endpoint = str(data.get("endpoint") or "")
    found = data.get("keys") or {}
    if not endpoint.startswith("https://") or not found.get("p256dh") or not found.get("auth"):
        raise ValueError("Not a push subscription.")
    device, _ = PushDevice.objects.update_or_create(
        endpoint=endpoint,
        defaults={"user": user, "p256dh": found["p256dh"], "auth": found["auth"], "label": label[:120]},
    )
    return device


def send_devices(devices, title, body, url="/", tag="", actions=None, extra=None):
    """Send one notification to the devices. Returns how many got it."""
    if not available():
        return 0
    from py_vapid import Vapid02  # RFC 8292 ("vapid t=..., k=..."), what Chrome, Firefox and Apple expect
    from pywebpush import WebPushException, webpush

    pem, _public = keys()
    vapid = Vapid02.from_pem(pem.encode())
    payload = json.dumps(
        {"title": title, "body": body, "url": url, "tag": tag, "actions": actions or [], **(extra or {})}
    )
    sent = 0
    for device in devices:
        info = {"endpoint": device.endpoint, "keys": {"p256dh": device.p256dh, "auth": device.auth}}
        try:
            webpush(info, payload, vapid_private_key=vapid, vapid_claims={"sub": _contact()}, ttl=86400, timeout=15)
        except WebPushException as exc:
            status = getattr(exc.response, "status_code", None)
            if status in (404, 410):  # the browser dropped it (notifications turned off, app removed)
                device.delete()
                continue
            device.last_error = str(exc)[:255]
            device.save(update_fields=["last_error"])
            logger.warning("Push to %s failed: %s", device, exc)
            continue
        except Exception as exc:  # no connection etc.: try again next time
            device.last_error = str(exc)[:255]
            device.save(update_fields=["last_error"])
            logger.warning("Push to %s failed: %s", device, exc)
            continue
        device.last_sent_at, device.last_error = timezone.now(), ""
        device.save(update_fields=["last_sent_at", "last_error"])
        sent += 1
    return sent


def send(users, title, body, url="/", **kw):
    from .models import PushDevice

    with use_db(DEFAULT_DB):
        devices = list(PushDevice.objects.filter(user__in=users, user__is_active=True).select_related("user"))
        return send_devices(devices, title, body, url, **kw)
