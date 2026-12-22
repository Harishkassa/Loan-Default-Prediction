"""The monthly report as one web page with two separate checks: drift, and approval rates."""
from html import escape

_STYLE = """
body { font: 16px/1.5 system-ui, sans-serif; max-width: 860px; margin: 0 auto; padding: 24px 16px; color: #1d2430; background: #fff; }
h1 { margin: 0; } h2 { margin: 0 0 4px; }
section { border: 1px solid #d5dae2; border-radius: 10px; padding: 20px; margin-top: 24px; }
table { border-collapse: collapse; width: 100%; margin: 12px 0; }
th, td { text-align: left; padding: 6px 8px; border-bottom: 1px solid #e6e9ee; }
.quiet { color: #5a6475; margin: 0; }
@media (max-width: 500px) { section { padding: 12px; } th, td { padding: 6px 4px; font-size: 14px; } td:first-child { overflow-wrap: anywhere; } }
.ok { color: #17693a; } .warning { color: #a3220f; font-weight: 600; } .few { color: #5a6475; }
"""
_STATUS = {
    "ok": '<span class="ok">OK</span>',
    "warning": '<span class="warning">Warning</span>',
    "too few": '<span class="few">Too few to judge</span>',
    "not yet": '<span class="few">Not judged yet</span>',
}


def report_page(summary: dict) -> str:
    if "note" in summary:
        checks = f"<section><p>{escape(summary['note'])}</p></section>"
    else:
        checks = _drift(summary["drift"]) + _approval(summary["approval"])
    return f"""<!DOCTYPE html>
<html lang="en">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Monthly report {summary['month']}</title><style>{_STYLE}</style></head>
<body>
<h1>Monthly report {summary['month']}</h1>
<p class="quiet">{summary['applications']:,} applications. The report only informs: nothing changes by itself.</p>
{checks}
</body>
</html>
"""


def _drift(drift: dict) -> str:
    rows: list[tuple[str, ...]] = [
        (column, f"{result['p_value']:.5f}", f"{result['psi']:.3f}",
         _STATUS["warning" if result["drifted"] else "ok"])
        for column, result in drift["columns"].items()
    ]
    rows += [(column, "", "", _STATUS["not yet"]) for column in drift["not_judged_yet"]]
    waiting = (
        '<p class="quiet">Our own rules set the columns not judged yet, so they are compared with'
        " our own first three months, or longer until there are 300 applications.</p>"
        if drift["not_judged_yet"] else ""
    )
    return f"""<section id="drift">
<h2>1. Drift check</h2>
<p class="quiet">Do this month's applicants still look like the ones the model learned from?</p>
{_table(("Column", "p-value", "PSI", "Result"), rows)}
<p class="quiet">Warning = p-value below {drift['limit']:.5f} (the change is not chance) and PSI {drift['psi_limit']}
or more (the change is big). Look for the cause first: wrong data, or really different customers?</p>
{waiting}
<p><a href="drift.html">Charts for each column</a>. That page looks only at the p-value,
so it can call a small change "Detected", and it says "Dataset Drift is detected" only if half of the
columns changed. The table above is the one that counts.</p>
</section>"""


def _approval(approval: dict) -> str:
    rows: list[tuple[str, ...]] = [
        (group, f"{result['decided']:,}", f"{result['rate']:.0%}", _STATUS[result["status"]])
        for group, result in approval["groups"].items()
    ]
    return f"""<section id="approval">
<h2>2. Approval rates by age group</h2>
<p class="quiet">Does every age group get offers about as often as the others?</p>
{_table(("Age", "Decided", "Got an offer", "Result"), rows)}
<p class="quiet">Warning = below {approval['lowest_allowed']:.0%}, which is {approval['lowest_share']:.0%} of the best
group's rate ({approval['best']:.0%}). This is not the fairness check of a new model: that one
compares people with the same real result, and runs with every retraining.</p>
</section>"""


def _table(head: tuple[str, ...], rows: list[tuple[str, ...]]) -> str:
    """The last cell of a row is ready HTML, the others are text."""
    lines = "".join(
        "<tr>" + "".join(f"<td>{escape(cell)}</td>" for cell in cells) + f"<td>{last}</td></tr>"
        for *cells, last in rows
    )
    return f"<table><tr>{''.join(f'<th>{escape(name)}</th>' for name in head)}</tr>{lines}</table>"
