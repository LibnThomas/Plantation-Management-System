"""
Send by WhatsApp: a payslip, a harvest, a processing batch, a Daily Labour Count, attendance or individual
work details as a WhatsApp message - one record, or several ticked in the list (one line each, with totals).

No WhatsApp account or key is needed: the page opens WhatsApp (the app on a phone, WhatsApp Web / Desktop
on a computer) with the number and the message filled in, and the user presses Send there. Before that
both can be changed (static/js/whatsapp.js). The number is filled in from the app's own contacts: the
employee or gang leader paid, or for harvest / processing the number in App Settings > WhatsApp.
"""

from decimal import Decimal

from core import appsettings, dates
from core.i18n import field_label, ui

from . import models as m
from . import payroll
from .templatetags.estate_tags import inr, num

SLUGS = ("salary-payments", "harvests", "processing", "group-work", "attendance", "work-entries")
MAX_ROWS = 500  # ticked rows sent in one message


def _line(model, name, value):
    return f"{field_label(model, name)}: {value}"


def _head(title):
    app = appsettings.current()
    return f"*{title}* – {app.estate_name}" if app.estate_name else f"*{title}*"


def _unit(product):
    return f" {product.unit}" if product and product.unit_id else ""


def _pieces(workers, wage, amount):
    return f"{num(workers)} × {inr(wage)} = {inr(amount)}"


def _payslip(p):
    sp = m.SalaryPayment
    who = p.payee_name + (f" ({p.employee.employee_code})" if p.employee_id and p.employee.employee_code else "")
    out = [_head(ui("Salary slip")), who, f"{ui('Period')}: {dates.fmt(p.period_from)} – {dates.fmt(p.period_to)}"]
    if p.plots_text:
        out.append(f"{ui('Plots')}: {p.plots_text}")
    out.append("")
    if p.is_labour_count:
        out.append(f"{ui('Man-days (workers × days)')}: {num(p.days_worked)}")
    else:
        out.append(
            f"{ui('Days worked ({full} full + {half} half)', full=num(p.full_days), half=num(p.half_days))}: "
            f"{num(p.days_worked)}"
        )
    for x in p.breakdown or []:
        out.append(_pieces(Decimal(x["days"]), Decimal(x["rate"]), Decimal(x["basic"])))
    out.append(f"{field_label(sp, 'basic_amount')}: {inr(p.basic_amount)}")
    if p.ot_amount:
        out.append(f"{ui('Overtime')} ({num(p.ot_hours)} h): {inr(p.ot_amount)}")
    if p.bonus:
        out.append(f"{ui('Bonus / Incentive')}: {inr(p.bonus)}")
    if p.previous_pending:
        out.append(f"{ui('Previous pending (added)')}: {inr(p.previous_pending)}")
    if p.advance_deduction:
        out.append(f"{ui('Advance')}: - {inr(p.advance_deduction)}")
    if p.other_deduction:
        out.append(f"{ui('Other (PF/ESI etc.)')}: - {inr(p.other_deduction)}")
    app = appsettings.current()
    out.append(f"*{ui('Net payable')}: {app.currency_symbol} {inr(p.net_amount)}*")
    if p.amount_paid:
        paid = f"{ui('Paid')}: {inr(p.amount_paid)}"
        out.append(paid + (f" · {ui('Pending')}: {inr(p.balance)}" if p.balance > 0 else ""))
    return "\n".join(out)


def _payslip_days(p):
    """The payslip's Detailed information, one line a day."""
    if p.is_labour_count:
        job_ids = {x["job_id"] for x in p.breakdown or [] if x.get("job_id")}
        rows = payroll.count_days(p.period_from, p.period_to, p.gang_leader_id, p.plot_ids or None, job_ids or None)
    else:
        rows = []
        payroll.calculate(p.employee, p.period_from, p.period_to, block_ids=p.plot_ids or None, days=rows)
    out = ["", f"*{ui('Day by day')}*"]
    for r in rows:
        who = f"{num(r['workers'])}" if p.is_labour_count else r["status"]
        parts = ", ".join(f"{num(x['days'])} × {inr(x['rate'])}" for x in r["pieces"]) or "–"
        ot = f" + {ui('OT')} {num(r['ot_hours'])} h" if r["ot_hours"] else ""
        out.append(f"{dates.fmt(r['date'])} · {who}: {parts}{ot} = {inr(r['total'])}")
    totals = payroll.day_totals(rows)
    out.append(f"*{ui('Total')}*")
    out += [_pieces(x["days"], x["rate"], x["amount"]) for x in totals["lines"]]
    if totals["ot_amount"]:
        out.append(f"{ui('Overtime')} {num(totals['ot_hours'])} h = {inr(totals['ot_amount'])}")
    out.append(f"= {inr(totals['total'])}")
    return "\n".join(out)


def _harvest(h):
    H, unit = m.Harvest, _unit(h.product)
    out = [_head(ui("Harvest")), _line(H, "date", dates.fmt(h.date)), _line(H, "product", h.product)]
    if h.block_id:
        out.append(_line(H, "block", h.block))
    if h.harvest_round:
        out.append(_line(H, "harvest_round", h.harvest_round))
    out.append(f"*{field_label(H, 'quantity')}: {num(h.quantity)}{unit}*")
    values, _bad = m.parse_weighings(h.weighings)
    if len(values) > 1:
        out.append(f"{field_label(H, 'weighings')}: {' + '.join(num(v) for v in values)} = {num(sum(values))}")
    if h.quality_notes:
        out.append(_line(H, "quality_notes", h.quality_notes))
    people = (h.ind_people or 0) + (h.count_people or 0)
    if people and h.per_hour:
        out.append(f"{ui('People')}: {num(people)} · {field_label(H, 'total_hours')}: {num(h.total_hours)}")
        out.append(_line(H, "per_hour", f"{num(h.per_hour)}{unit}"))
        out.append(_line(H, "per_person_full_day", f"{num(h.per_person_full_day)}{unit}"))
    if h.remarks:
        out.append(_line(H, "remarks", h.remarks))
    return "\n".join(out)


def _processing(b):
    B, unit = m.ProcessingBatch, _unit(b.product)
    out = [_head(ui("Processing batch")), _line(B, "batch_no", b.batch_no), _line(B, "date", dates.fmt(b.date))]
    out += [_line(B, "product", b.product), _line(B, "process_type", b.process_type)]
    if b.block_id:
        out.append(_line(B, "block", b.block))
    out.append(_line(B, "input_quantity", f"{num(b.input_quantity)}{unit}"))
    out.append(f"*{field_label(B, 'output_quantity')}: {num(b.output_quantity)}{unit}*")
    out.append(_line(B, "recovery_percent", f"{num(b.recovery_percent)} %"))
    out.append(_line(B, "conversion_ratio", num(b.conversion_ratio)))
    if b.output_grade:
        out.append(_line(B, "output_grade", b.output_grade))
    if b.total_cost:
        out.append(_line(B, "total_cost", inr(b.total_cost)))
    if b.remarks:
        out.append(_line(B, "remarks", b.remarks))
    return "\n".join(out)


def _labour_count(g):
    G = m.GroupWorkEntry
    out = [_head(ui("Daily Labour Count")), _line(G, "date", dates.fmt(g.date))]
    if g.gang_leader_id:
        out.append(_line(G, "gang_leader", g.gang_leader))
    out.append(_line(G, "job_type", g.job_type))
    if g.block_id:
        out.append(_line(G, "block", g.block))
    out.append(_line(G, "workers_count", num(g.workers_count)))
    pieces = g.wage_pieces()
    for workers, wage, _rest in [x for x in pieces if x[2]] + [x for x in pieces if not x[2]]:
        if workers:
            out.append(_pieces(workers, wage, Decimal(workers) * Decimal(wage or 0)))
    out.append(_line(G, "total_wages", inr(g.total_wages)))
    if g.ot_amount:
        out.append(f"{ui('Overtime')}: {num(g.ot_total_hours)} h = {inr(g.ot_amount)}")
    out.append(f"*{field_label(G, 'total_cost')}: {inr(g.total_cost)}*")
    if g.remarks:
        out.append(_line(G, "remarks", g.remarks))
    return "\n".join(out)


def _attendance(a):
    A = m.Attendance
    out = [_head(ui("Attendance")), _line(A, "date", dates.fmt(a.date)), _line(A, "employee", a.employee)]
    out.append(f"*{field_label(A, 'status')}: {a.status}*")
    if a.job_type_id:
        out.append(_line(A, "job_type", a.job_type))
    if a.block_id:
        out.append(_line(A, "block", a.block))
    if a.ot_hours:
        out.append(_line(A, "ot_hours", f"{num(a.ot_hours)} h"))
    if a.remarks:
        out.append(_line(A, "remarks", a.remarks))
    return "\n".join(out)


def _work_entry(w):
    W = m.WorkEntry
    out = [
        _head(ui("Work Details - Individual")),
        _line(W, "date", dates.fmt(w.date)),
        _line(W, "employee", w.employee),
    ]
    out.append(_line(W, "job_type", w.job_type))
    if w.block_id:
        out.append(_line(W, "block", w.block))
    out.append(_line(W, "wage", inr(w.wage)))
    if w.ot_hours:
        out.append(f"{ui('Overtime')}: {num(w.ot_hours)} h × {inr(w.ot_rate)} = {inr(w.ot_amount)}")
    if w.output_quantity:
        out.append(_line(W, "output_quantity", num(w.output_quantity)))
    out.append(f"*{field_label(W, 'total_amount')}: {inr(w.total_amount)}*")
    if w.remarks:
        out.append(_line(W, "remarks", w.remarks))
    return "\n".join(out)


# ---------------------------------------------------------------------------- several rows ticked in a list
def _period(rows, attr="date"):
    days = [getattr(r, attr) for r in rows]
    first, last = min(days), max(days)
    return dates.fmt(first) if first == last else f"{dates.fmt(first)} – {dates.fmt(last)}"


def _many_attendance(rows):
    out = [_head(ui("Attendance")), _period(rows)]
    people = {}
    for a in rows:
        people.setdefault(a.employee_id, []).append(a)
    for items in people.values():
        if len(people) > 1:
            out += ["", f"*{items[0].employee}*"]
        full = half = leave = 0
        ot = Decimal(0)
        for a in items:
            extra = [str(a.block)] if a.block_id else []
            if a.ot_hours:
                extra.append(f"{ui('OT')} {num(a.ot_hours)} h")
            out.append(" · ".join([dates.fmt(a.date), str(a.status), *extra]))
            fraction = a.status.pay_fraction or 0
            full += fraction >= 1
            half += 0 < fraction < 1
            leave += not fraction and a.status.is_leave
            ot += a.ot_hours or 0
        summary = f"{ui('Full days')}: {full} · {ui('Half days')}: {half}"
        summary += f" · {ui('Leave days')}: {leave}" if leave else ""
        summary += f" · {ui('OT')}: {num(ot)} h" if ot else ""
        out.append(f"*{summary}*")
    if len(people) == 1:
        out.insert(1, str(rows[0].employee))
    return "\n".join(out)


def _many_work_entries(rows):
    out = [_head(ui("Work Details - Individual")), _period(rows), ""]
    one = len({w.employee_id for w in rows}) == 1
    if one:
        out.insert(1, str(rows[0].employee))
    for w in rows:
        parts = [dates.fmt(w.date)] + ([] if one else [str(w.employee)]) + [str(w.job_type)]
        if w.block_id:
            parts.append(str(w.block))
        pay = inr(w.wage) + (f" + {ui('OT')} {num(w.ot_hours)} h {inr(w.ot_amount)}" if w.ot_hours else "")
        out.append(" · ".join(parts) + f": {pay} = {inr(w.total_amount)}")
    total = sum((w.total_amount or 0 for w in rows), Decimal(0))
    out.append(f"*{ui('Total')}: {inr(total)}* ({len(rows)})")
    return "\n".join(out)


def _many_harvests(rows):
    out, totals = [_head(ui("Harvest")), _period(rows), ""], {}
    for h in rows:
        parts = [dates.fmt(h.date), str(h.product)] + ([str(h.block)] if h.block_id else [])
        parts += [h.harvest_round] if h.harvest_round else []
        out.append(" · ".join(parts) + f": {num(h.quantity)}{_unit(h.product)}")
        t = totals.setdefault(str(h.product), [Decimal(0), _unit(h.product)])
        t[0] += h.quantity or 0
    out += [f"*{ui('Total')} {name}: {num(qty)}{unit}*" for name, (qty, unit) in totals.items()]
    return "\n".join(out)


def _many_processing(rows):
    out, totals = [_head(ui("Processing batch")), _period(rows), ""], {}
    for b in rows:
        unit = _unit(b.product)
        out.append(
            f"{dates.fmt(b.date)} · {b.batch_no} · {b.product}: {num(b.input_quantity)}{unit} → "
            f"{num(b.output_quantity)}{unit} ({num(b.recovery_percent)} %)"
        )
        t = totals.setdefault(str(b.product), [Decimal(0), Decimal(0), unit])
        t[0] += b.input_quantity or 0
        t[1] += b.output_quantity or 0
    for name, (qin, qout, unit) in totals.items():
        out.append(f"*{ui('Total')} {name}: {num(qin)}{unit} → {num(qout)}{unit}*")
    return "\n".join(out)


def _many_labour_counts(rows):
    out, per_wage = [_head(ui("Daily Labour Count")), _period(rows), ""], {}
    for g in rows:
        pieces = g.wage_pieces(list(g.pay_lines.all()))
        pieces = [x for x in pieces if x[2]] + [x for x in pieces if not x[2]]
        parts = [dates.fmt(g.date)] + ([str(g.gang_leader)] if g.gang_leader_id else []) + [str(g.job_type)]
        pay = ", ".join(f"{num(w)} × {inr(r)}" for w, r, _rest in pieces if w)
        ot = f" + {ui('OT')} {inr(g.ot_amount)}" if g.ot_amount else ""
        out.append(" · ".join(parts) + f" · {num(g.workers_count)}: {pay}{ot} = {inr(g.total_cost)}")
        for w, r, _rest in pieces:
            if w:
                t = per_wage.setdefault(Decimal(r or 0), [Decimal(0), Decimal(0)])
                t[0] += w
                t[1] += Decimal(w) * Decimal(r or 0)
    out.append(f"*{ui('Total')}*")
    for wage, (workers, amount) in sorted(per_wage.items(), key=lambda x: -x[1][0]):
        out.append(_pieces(workers, wage, amount))
    ot = sum((g.ot_amount or 0 for g in rows), Decimal(0))
    if ot:
        out.append(f"{ui('Overtime')}: {inr(ot)}")
    out.append(f"*= {inr(sum((g.total_cost or 0 for g in rows), Decimal(0)))}*")
    return "\n".join(out)


def _many_payslips(rows):
    app = appsettings.current()
    out = [_head(ui("Salary slip")), ""]
    for p in rows:
        line = f"{p.payee_name} · {dates.fmt(p.period_from)} – {dates.fmt(p.period_to)}: {inr(p.net_amount)}"
        if p.amount_paid and p.balance > 0:
            line += f" ({ui('Pending')} {inr(p.balance)})"
        out.append(line)
    out.append(
        f"*{ui('Net payable')}: {app.currency_symbol} {inr(sum((p.net_amount or 0 for p in rows), Decimal(0)))}*"
    )
    return "\n".join(out)


MANY = {
    "salary-payments": _many_payslips,
    "harvests": _many_harvests,
    "processing": _many_processing,
    "group-work": _many_labour_counts,
    "attendance": _many_attendance,
    "work-entries": _many_work_entries,
}


def _person(slug, obj):
    """Whom a record is about: (person with a phone, name) - employee, gang leader or payroll payee."""
    if slug == "salary-payments":
        return (obj.employee if obj.employee_id else obj.gang_leader), obj.payee_name
    if slug == "group-work":
        return obj.gang_leader, str(obj.gang_leader or "")
    if slug in ("attendance", "work-entries"):
        return obj.employee, str(obj.employee)
    return None, ""


def recipient(slug, rows):
    """(phone, name) for ticked rows: the person's when they are all about the same person, the App Settings
    number for harvest / processing, else none (typed or chosen in WhatsApp)."""
    if slug in ("harvests", "processing"):
        return appsettings.current().whatsapp_number, ""
    people = {_person(slug, r)[1] for r in rows}
    person, name = _person(slug, rows[0])
    if len(people) == 1 and person is not None:
        return person.phone or "", name
    return "", ""


def message_many(slug, rows):
    """Several records ticked in a list: one line each with totals (one record: its full message)."""
    if len(rows) == 1:
        return message(slug, rows[0])
    phone, name = recipient(slug, rows)
    return {"phone": phone, "name": name, "text": MANY[slug](rows)}


def flat(text):
    """A list cell made for the PDF in one line: "24\\n7 × 940.00\\n17 × 860.00" -> "24 (7 × 940.00, 17 × 860.00)"."""
    lines = [x.strip() for x in str(text if text is not None else "").split("\n") if x.strip()]
    if not lines:
        return ""
    return lines[0] + (f" ({', '.join(lines[1:])})" if len(lines) > 1 else "")


def columns_message(title, rows, columns, cell, totals=None, date_field=None):
    """The ticked rows with only the columns chosen in the WhatsApp window: one row - "Label: value" lines;
    several - a line of headings, then one line a row (values joined by ·) and the totals of the chosen
    columns that have one. cell(row, name) -> the value as text; totals: [(label, text)]."""
    out = [_head(title)]
    if len(rows) == 1:
        for c in columns:
            value = flat(cell(rows[0], c["name"]))
            if value:
                out.append(f"{c['label']}: {value}")
        return "\n".join(out)
    if date_field:
        out.append(_period(rows, date_field))
    out += ["", "_" + " · ".join(c["label"] for c in columns) + "_"]
    out += [" · ".join(flat(cell(r, c["name"])) or "–" for c in columns) for r in rows]
    if totals:
        out.append(f"*{ui('Total')}* ({len(rows)}): " + " · ".join(f"{label}: {flat(text)}" for label, text in totals))
    return "\n".join(out)


def queryset(slug, model):
    """The records with what their messages read (one query, not one per row)."""
    related = {
        "salary-payments": ("employee", "gang_leader"),
        "harvests": ("product__unit", "block"),
        "processing": ("product__unit", "block", "process_type"),
        "group-work": ("gang_leader", "job_type", "block"),
        "attendance": ("employee", "status", "job_type", "block"),
        "work-entries": ("employee", "job_type", "block"),
    }[slug]
    qs = model.objects.select_related(*related)
    return qs.prefetch_related("pay_lines") if slug == "group-work" else qs


def message(slug, obj):
    """{"phone", "name", "text", "more"}: the number to send to (from the app's contacts, may be empty),
    whose it is, the message, and for a payslip the message with the day by day details."""
    app = appsettings.current()
    if slug == "salary-payments":
        person = obj.employee if obj.employee_id else obj.gang_leader
        text = _payslip(obj)
        return {
            "phone": getattr(person, "phone", "") or "",
            "name": obj.payee_name,
            "text": text,
            "more": text + "\n" + _payslip_days(obj),
        }
    if slug == "group-work":
        leader = obj.gang_leader
        return {"phone": leader.phone if leader else "", "name": str(leader or ""), "text": _labour_count(obj)}
    if slug in ("attendance", "work-entries"):
        text = _attendance(obj) if slug == "attendance" else _work_entry(obj)
        return {"phone": obj.employee.phone or "", "name": str(obj.employee), "text": text}
    text = _harvest(obj) if slug == "harvests" else _processing(obj)
    return {"phone": app.whatsapp_number, "name": "", "text": text}


def contacts():
    """The app's people with a phone number, for the number box's suggestions: [(name, phone)]."""
    employees = m.Employee.objects.filter(is_active=True).exclude(phone="").order_by("full_name")
    leaders = m.GangLeader.objects.filter(is_active=True).exclude(phone="").order_by("name")
    return [(e.full_name, e.phone) for e in employees] + [(g.name, g.phone) for g in leaders]
