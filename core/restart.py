"""Restart the app after App Settings > Database switched the database (it is read only at start)."""

import os
import signal
import sys
import threading


def schedule(delay=1.5):
    """Restart shortly (after the page has been sent). True if this server can restart itself.

    - `manage.py runserver`: the server process ends with code 3 and Django starts it again
    - gunicorn: the main process is asked (HUP) to start fresh workers
    Other servers: False - restart them by hand."""
    if os.environ.get("RUN_MAIN") == "true":  # the runserver child process
        action = lambda: os._exit(3)  # noqa: E731
    elif "gunicorn" in sys.modules and os.getppid() > 1:
        action = lambda: os.kill(os.getppid(), signal.SIGHUP)  # noqa: E731
    else:
        return False
    timer = threading.Timer(delay, action)
    timer.daemon = True
    timer.start()
    return True
