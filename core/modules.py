"""
Modules the master login can turn on or off (the same idea as the Press Management System).

Each module is one item of the side menu. When a module is off, everybody except the master login
stops seeing it (side menu, bottom bar, dashboard buttons, "Add new" entries and any other link to
it) and its pages can't be opened, even by typing the address (core.middleware.ModuleGateMiddleware).
The master login still sees it, marked "Off". No data is deleted: switching a module on again
brings everything back.

Rules are address prefixes; the longest matching prefix decides, so e.g. "Mark Daily Attendance"
(/m/attendance/daily/) can be on while "Attendance" (/m/attendance/) is off.
The dashboard and App Settings can't be turned off.
"""

from .i18n import N_, tr, ui

# module groups in menu order: (key, label)
GROUPS = [
    ("Quick", N_("Quick entry")),
    ("Workforce", "Workers & Work"),
    ("Salary", "Salary"),
    ("Field", "Fertilizer & Field"),
    ("Production", "Production"),
    ("Finance", "Sales & Expenses"),
    ("Reports", N_("Reports & Analysis")),
    ("Masters", "Setup / Masters"),
    ("Other", N_("Other")),
]
# extra addresses of registry modules (besides /m/<slug>/ and its Django admin page)
EXTRA = {
    "attendance": ["/m/attendance/calendar/"],
    "salary-payments": ["/m/payroll/"],
    "salary-paid": ["/m/payroll/payment/"],
    "field-operations": ["/m/chemical-use/", "/admin/estate/fieldoperationinput/"],
    "group-work": ["/admin/estate/groupworkpayline/"],
    "processing": ["/admin/estate/processinginput/"],
}


def _registry_modules():
    from estate.registry import MODULES

    out = []
    for cfg in MODULES:
        if not cfg.in_menu:
            continue
        paths = [f"/m/{cfg.slug}/", f"/admin/estate/{cfg.model._meta.model_name}/", *EXTRA.get(cfg.slug, [])]
        out.append({"key": cfg.slug, "label": tr(f"module:{cfg.slug}", cfg.title), "group": cfg.group, "paths": paths})
    return out


def all_modules():
    """[{key, label, group, paths}] in menu order."""
    from estate.registry import LOOKUP_MODULES

    mods = [
        {
            "key": "attendance-daily",
            "label": ui("Mark Daily Attendance"),
            "group": "Quick",
            "paths": ["/m/attendance/daily/"],
        },
        {
            "key": "payroll-generate",
            "label": ui("Generate Payroll"),
            "group": "Quick",
            "paths": ["/m/payroll/generate/"],
        },
        *_registry_modules(),
        {"key": "analysis", "label": ui("Analysis"), "group": "Reports", "paths": ["/reports/analysis/"]},
        {"key": "report-builder", "label": ui("Report Builder"), "group": "Reports", "paths": ["/reports/builder/"]},
        {
            "key": "lists",
            "label": ui("Drop-down lists"),
            "group": "Other",
            "paths": [
                "/m/lists/",
                *[f"/m/{c.slug}/" for c in LOOKUP_MODULES],
                *[f"/admin/estate/{c.model._meta.model_name}/" for c in LOOKUP_MODULES],
            ],
        },
        {
            "key": "labels",
            "label": ui("Labels & translations"),
            "group": "Other",
            "paths": ["/settings/labels/", "/admin/core/label/"],
        },
        {"key": "demo", "label": ui("Demo mode"), "group": "Other", "paths": ["/settings/demo/"]},
    ]
    order = [g for g, _ in GROUPS]
    return sorted(mods, key=lambda m: order.index(m["group"]))  # stable: menu order inside each group


def keys():
    return [m["key"] for m in all_modules()]


_rules = []


def rules():
    """[(prefix, key)], longest first (worked out once)."""
    if not _rules:
        pairs = [(p, m["key"]) for m in all_modules() for p in m["paths"]]
        _rules.extend(sorted(pairs, key=lambda pk: len(pk[0]), reverse=True))
    return _rules


def module_for(path):
    """The module an address belongs to (None: it belongs to no module, e.g. the dashboard)."""
    for prefix, key in rules():
        if path.startswith(prefix):
            return key
    return None


def off_keys(request=None):
    """Keys of the modules that are turned off (read once per request)."""
    if request is not None and hasattr(request, "_pms_modules_off"):
        return request._pms_modules_off
    from django.db import DatabaseError

    from .models import ModuleSetting

    try:
        off = set(ModuleSetting.objects.filter(enabled=False).values_list("key", flat=True))
    except DatabaseError:  # before migrate
        off = set()
    if request is not None:
        request._pms_modules_off = off
    return off


def is_off(request, path):
    key = module_for(path)
    return bool(key and key in off_keys(request))


def is_off_for(request, path):
    """Off for this user (the master login still uses modules that are off)."""
    return not getattr(request, "is_master", False) and is_off(request, path)


def browser_rules(request):
    """What the pages need to hide (or, for the master login, mark) links to modules that are off."""
    off = off_keys(request)
    if not off:
        return None
    return {
        "rules": [[p, k] for p, k in rules()],
        "off": sorted(off),
        "hide": not getattr(request, "is_master", False),
        "label": ui("Off"),
    }


def grouped(off):
    """For App Settings > Modules: [(group label, [module + "enabled"])]."""
    labels = dict(GROUPS)
    out = []
    for m in all_modules():
        m["enabled"] = m["key"] not in off
        if not out or out[-1][0] != m["group"]:
            out.append((m["group"], []))
        out[-1][1].append(m)
    return [(tr(f"menu:{g}", labels[g]) if g in dict(_menu_groups()) else ui(labels[g]), mods) for g, mods in out]


def _menu_groups():
    from estate.registry import MENU_GROUPS

    return MENU_GROUPS
