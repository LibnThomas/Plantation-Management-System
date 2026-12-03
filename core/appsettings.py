"""The installation's App Settings row, loaded once per request, plus the theme CSS made from it."""

import contextvars

from django.db import DatabaseError

_current = contextvars.ContextVar("pms_app_settings", default=None)


def load():
    """Read the settings row (one query) and keep it for the rest of this request. The logo image is
    left out (pages only need logo_type); it is read when the logo itself is served."""
    from .models import AppSettings

    try:
        app = AppSettings.objects.select_related("font").defer("logo").get_or_create(pk=1)[0]
    except DatabaseError:  # tables not created yet (first migrate)
        app = AppSettings(pk=1)
    _current.set(app)
    return app


def current():
    return _current.get() or load()


def forget():
    _current.set(None)


# ---------------------------------------------------------------------------
# Colours
# ---------------------------------------------------------------------------
def _rgb(hex_color):
    h = hex_color.lstrip("#")
    return tuple(int(h[i : i + 2], 16) for i in (0, 2, 4))


def _hex(rgb):
    return "#" + "".join(f"{max(0, min(255, round(c))):02x}" for c in rgb)


def mix(hex_color, other, amount):
    """Blend towards another colour (amount 0..1)."""
    a, b = _rgb(hex_color), _rgb(other)
    return _hex([x + (y - x) * amount for x, y in zip(a, b, strict=True)])


def luminance(hex_color):
    def channel(c):
        c /= 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (channel(c) for c in _rgb(hex_color))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(c1, c2):
    l1, l2 = sorted((luminance(c1), luminance(c2)), reverse=True)
    return (l1 + 0.05) / (l2 + 0.05)


WHITE, INK = "#ffffff", "#1f2328"


def text_on(color):
    """White or dark text, whichever reads better on this colour."""
    return WHITE if contrast(color, WHITE) >= contrast(color, INK) else INK


def readable_on_white(color, start=0.0):
    """The colour darkened (at least `start`) until text in it can be read on white."""
    amount, shade = start, mix(color, "#000000", start)
    while contrast(shade, WHITE) < 4.5 and amount < 0.95:
        amount += 0.05
        shade = mix(color, "#000000", amount)
    return shade


def theme_vars(primary, header, background):
    """CSS variables for the three theme colours. Any colours work: lighter / darker shades are worked
    out, text on the main and top bar colours turns dark on light picks, and text in the main colour
    is darkened until it can be read on white."""
    p, head, bg = primary.lower(), header.lower(), background.lower()
    r, g, b = _rgb(p)
    ink = readable_on_white(p)
    p2 = mix(p, WHITE, 0.15)
    on_head = text_on(head)
    # the top bar runs from the top bar colour to a lighter main colour; if the text that suits the two
    # ends differs, it stays one colour so its text is readable all along
    head_2 = p2 if text_on(p2) == on_head else head
    return {
        "--pms-green": p,
        "--pms-green-2": p2,
        "--pms-green-dark": mix(p, "#000000", 0.2),
        "--pms-leaf": mix(p, WHITE, 0.9),
        "--pms-on-green": text_on(p),
        "--pms-ink": ink,
        "--pms-ink-2": mix(ink, WHITE, 0.15),
        "--pms-bg": bg,
        "--pms-head": head,
        "--pms-head-2": head_2,
        "--pms-on-head": on_head,
        "--bs-primary": p,
        "--bs-primary-rgb": f"{r},{g},{b}",
        "--bs-link-color": ink,
        "--bs-link-color-rgb": ",".join(str(c) for c in _rgb(ink)),
        "--bs-link-hover-color": mix(ink, "#000000", 0.2),
    }


def theme_css(app, text_size=100):
    """CSS variables for the chosen colours, font and text size (inserted in every page)."""
    font = app.font.css_stack if app.font_id and app.font else 'system-ui, -apple-system, "Segoe UI", Roboto, Arial'
    font = "".join(ch for ch in font if ch not in "<>{};")  # stays inside the CSS value
    size = app.base_font_size * text_size / 100
    colours = theme_vars(app.primary_color, app.header_color, app.background_color)
    return (
        ":root{"
        + "".join(f"{k}:{v};" for k, v in colours.items())
        + f'--pms-font:{font},"PMS Malayalam","PMS Tamil","PMS Devanagari",sans-serif;'
        + f"--pms-size:{size:.1f}px}}"
    )
