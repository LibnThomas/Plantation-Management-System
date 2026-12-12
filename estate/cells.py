"""
List cells shown another way than the plain field value (registry: ModuleConfig.cell_funcs / csv_extra).

Daily Labour Count: the "Total no. of workers" cell shows the count and, below it, how the workers were paid,
the same way as Generate Payroll:
    24
    7 × 940.00      the rest of the workers, at the wage per worker
    17 × 860.00     a wage line: paid a different wage that day
The list's total row adds these up over all the filtered entries, per work type and wage.
"""

from decimal import Decimal

from django.utils.html import format_html, format_html_join

from .templatetags.estate_tags import inr, num


def _pieces(entry):
    """[(workers, wage, at the usual wage)]: the workers at the wage per worker first, then the wage lines
    (pay_lines prefetched by the list)."""
    pieces = entry.wage_pieces(list(entry.pay_lines.all()))
    ordered = [p for p in pieces if p[2]] + [p for p in pieces if not p[2]]
    return [(Decimal(w), Decimal(r or 0), rest) for w, r, rest in ordered if w]


def _line(workers, wage):
    return f"{num(workers)} × {inr(wage)}"


def labour_workers(entry, plain=False):
    """One entry's workers cell."""
    lines = [_line(w, r) for w, r, _rest in _pieces(entry)]
    if plain:
        return "\n".join([num(entry.workers_count), *lines])
    return format_html(
        '<div class="fw-semibold">{}</div>{}',
        num(entry.workers_count),
        format_html_join("", '<div class="small text-nowrap text-muted">{}</div>', ((x,) for x in lines)),
    )


def labour_workers_total(queryset, plain=False):
    """Below the total row's workers: all the filtered entries, per work type and wage."""
    groups, jobs = {}, []  # (job, wage) -> [workers, at the usual wage]
    for entry in queryset.select_related("job_type").prefetch_related("pay_lines").order_by("date", "id"):
        job = str(entry.job_type)
        if job not in jobs:
            jobs.append(job)
        for workers, wage, rest in _pieces(entry):
            g = groups.setdefault((job, wage), [Decimal(0), False])
            g[0] += workers
            g[1] = g[1] or rest
    total = sum((g[0] for g in groups.values()), Decimal(0))
    # per work type: the usual wage first, then the most workers first
    keys = sorted(groups, key=lambda k: (jobs.index(k[0]), not groups[k][1], -groups[k][0], k[1]))
    lines = [(_line(groups[k][0], k[1]), k[0]) for k in keys]
    if plain:  # the PDF's total cell: the total too
        return "\n".join([num(total), *(f"{text} · {job}" for text, job in lines)])
    # the list shows the total itself; these lines go below it
    return format_html_join(
        "", '<div class="small text-nowrap fw-normal">{} <span class="badge badge-soft">{}</span></div>', lines
    )


def labour_workers_text(entry):
    """CSV: '7 × 940.00; 17 × 860.00'."""
    return "; ".join(_line(w, r) for w, r, _rest in _pieces(entry))
