"""Build site/index.html from data/*.csv and data/meta.json.

Standard library only. Plotly.js is loaded from a pinned CDN version and the
data is embedded in the page, so the output is a single static file.
"""

from __future__ import annotations

import csv
import html
import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
OUT = ROOT / "site" / "index.html"
LOCAL_TZ = ZoneInfo("America/Chicago")
PLOTLY = "https://cdn.jsdelivr.net/npm/plotly.js-dist-min@2.35.2/plotly.min.js"

START = "2015-01-01"
LINE_1 = "#2a78d6"   # blue
LINE_2 = "#eb6834"   # orange
INK = "#1a1a1a"
MUTED = "#6b6b6b"
GRID = "#cfcfcf"

# Two pages of up to four charts each. `decimals` drives both the
# bottom-right latest-value label and the hover text.
PAGES = [
    [
        {"name": "cpi", "decimals": 1, "band": (1.5, 3.5)},
        {"name": "policy_rate", "decimals": 2,
         "lines": [("policy_rate", LINE_1), ("real_rate", LINE_2)], "zero": True},
        {"name": "usdron", "decimals": 4},
        {"name": "reer", "decimals": 1},
    ],
    [
        {"name": "gdp_growth", "decimals": 1, "zero": True},
        {"name": "yield_spread", "decimals": 0},
    ],
]


def read_csv(name: str) -> list[dict]:
    p = DATA / f"{name}.csv"
    if not p.exists():
        return []
    with p.open(newline="") as f:
        return list(csv.DictReader(f))


def fmt_date(d: str, freq: str, period: str | None = None) -> str:
    dt = datetime.strptime(d[:10], "%Y-%m-%d")
    if freq.startswith("quarterly"):
        return f"Q{(dt.month - 1) // 3 + 1} {dt.year}"
    if freq.startswith("daily"):
        return f"{dt.day} {dt:%b %Y}"
    return f"{dt:%b %Y}"


def fmt_local(iso: str | None) -> str:
    if not iso:
        return "never"
    dt = datetime.fromisoformat(iso).astimezone(LOCAL_TZ)
    return dt.strftime("%b %-d, %Y, %-I:%M %p %Z")


def chart_spec(cfg: dict, meta: dict) -> dict | None:
    m = meta.get(cfg["name"])
    rows = read_csv(cfg["name"])
    if not m or not rows:
        return None
    lines = cfg.get("lines") or [("value", LINE_1)]
    traces = []
    for col, color in lines:
        pts = [(r["date"], float(r[col])) for r in rows if r.get(col) not in ("", None) and r["date"] >= START]
        traces.append({
            "x": [p[0] for p in pts], "y": [p[1] for p in pts],
            "name": m.get("series", {}).get(col, m["title"]),
            "color": color,
        })
    freq = m["frequency"]
    d = cfg["decimals"]
    latest = f"{m['latest_value']:,.{d}f}; {fmt_date(m['latest_date'], freq)}"
    last_x = max(t["x"][-1] for t in traces if t["x"])
    return {
        "id": cfg["name"],
        "title": m["title"],
        "subtitle": m["subtitle"],
        "source": m["source_label"],
        "latest": latest,
        "stale": "last_error" in m,
        "note": m.get("note"),
        "decimals": d,
        "band": cfg.get("band"),
        "zero": cfg.get("zero", False),
        "lastYear": int(last_x[:4]),
        "lastX": last_x,
        "traces": traces,
    }


def card_html(spec: dict | None) -> str:
    if spec is None:
        return '<section class="card empty"></section>'
    e = html.escape
    stale = ' <span class="stale" title="Latest fetch failed; showing previous data">(stale)</span>' if spec["stale"] else ""
    note = f'<p class="note">{e(spec["note"])}</p>' if spec.get("note") else ""
    legend = ""
    if len(spec["traces"]) > 1:
        items = "".join(f'<span><i style="background:{t["color"]}"></i>{e(t["name"])}</span>' for t in spec["traces"])
        legend = f'<div class="legend">{items}</div>'
    return f"""<section class="card">
  <h2>{e(spec["title"])}</h2>
  <p class="sub">{e(spec["subtitle"])}</p>{note}{legend}
  <div class="plot" id="plot-{spec["id"]}"></div>
  <div class="foot"><span>{e(spec["source"])}</span><span class="latest">{e(spec["latest"])}{stale}</span></div>
</section>"""


def build() -> Path:
    meta = json.loads((DATA / "meta.json").read_text())
    run = meta.get("_run", {})
    specs_by_page = [[chart_spec(c, meta) for c in page] for page in PAGES]

    refresh = f"Last successful refresh: {fmt_local(run.get('last_success_utc'))}"
    if run.get("last_run_failures"):
        failed = ", ".join(meta.get(n, {}).get("title", n) for n in run["last_run_failures"])
        refresh += (f" &middot; latest run {fmt_local(run.get('last_run_utc'))} could not update: "
                    f"{html.escape(failed)} (previous data kept)")

    pages_html = []
    for specs in specs_by_page:
        cards = specs + [None] * (4 - len(specs))
        pages_html.append(
            '<div class="page">\n<h1>Romania</h1>\n<div class="grid">\n'
            + "\n".join(card_html(s) for s in cards)
            + "\n</div>\n</div>"
        )

    charts = [s for page in specs_by_page for s in page if s]
    page = TEMPLATE.format(
        plotly=PLOTLY,
        refresh=refresh,
        pages="\n".join(pages_html),
        charts=json.dumps(charts, separators=(",", ":")),
        ink=INK, muted=MUTED, grid=GRID,
    )
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(page)
    return OUT


TEMPLATE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Romania Economic Dashboard</title>
<script src="{plotly}"></script>
<style>
  :root {{ --ink: {ink}; --muted: {muted}; --bg: #ffffff; }}
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; background: var(--bg); color: var(--ink);
         font: 14px/1.4 -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif; }}
  .refresh {{ max-width: 1180px; margin: 0 auto; padding: 14px 24px 0; color: var(--muted); font-size: 12px; }}
  .page {{ max-width: 1180px; margin: 0 auto; padding: 8px 24px 40px; }}
  .page + .page {{ border-top: 1px solid #eee; padding-top: 28px; }}
  h1 {{ font-size: 34px; font-weight: 600; letter-spacing: -0.01em; margin: 10px 0 18px; }}
  .grid {{ display: grid; grid-template-columns: 1fr 1fr; gap: 36px 48px; }}
  .card h2 {{ font-size: 15px; font-weight: 700; margin: 0; }}
  .card .sub {{ font-size: 12px; color: var(--muted); margin: 2px 0 0; }}
  .card .note {{ font-size: 11px; color: #a04a00; margin: 2px 0 0; }}
  .legend {{ display: flex; flex-wrap: wrap; gap: 4px 16px; font-size: 11px; color: var(--ink); margin-top: 6px; }}
  .legend i {{ display: inline-block; width: 14px; height: 2px; vertical-align: middle; margin-right: 6px; }}
  .plot {{ height: 260px; margin-top: 4px; }}
  .foot {{ display: flex; justify-content: space-between; gap: 12px; font-size: 11px; color: var(--muted); }}
  .foot .latest {{ color: var(--ink); font-variant-numeric: tabular-nums; white-space: nowrap; }}
  .stale {{ color: #a04a00; }}
  .card.empty {{ min-height: 1px; }}
  @media (max-width: 760px) {{
    .refresh, .page {{ padding-left: 16px; padding-right: 16px; }}
    .grid {{ grid-template-columns: 1fr; gap: 28px; }}
    .card.empty {{ display: none; }}
    h1 {{ font-size: 28px; }}
  }}
  @media print {{ .page + .page {{ break-before: page; border-top: 0; }} }}
</style>
</head>
<body>
<div class="refresh">{refresh}</div>
{pages}
<script>
const CHARTS = {charts};
const GRID = "{grid}", MUTED = "{muted}";
for (const c of CHARTS) {{
  const multi = c.traces.length > 1;
  const fmt = ",." + c.decimals + "f";
  const data = c.traces.map(t => ({{
    x: t.x, y: t.y, name: t.name, type: "scatter", mode: "lines",
    line: {{ color: t.color, width: 1.6 }},
    hovertemplate: "%{{y:" + fmt + "}}<extra>" + (multi ? t.name : "") + "</extra>",
  }}));
  const years = [];
  for (let y = 2015; y <= c.lastYear; y += 3) years.push(y + "-01-01");
  const end = new Date(c.lastX); end.setMonth(end.getMonth() + 3);
  const shapes = [];
  const annotations = [];
  if (c.band) {{
    shapes.push({{ type: "rect", xref: "paper", x0: 0, x1: 1, y0: c.band[0], y1: c.band[1],
                   fillcolor: "#2a78d6", opacity: 0.10, line: {{ width: 0 }}, layer: "below" }});
    annotations.push({{ xref: "paper", x: 0.01, y: c.band[1], yanchor: "bottom", xanchor: "left",
                        text: "BNR target 2.5% ± 1 pt", showarrow: false,
                        font: {{ size: 10, color: MUTED }} }});
  }}
  const layout = {{
    margin: {{ l: 44, r: 8, t: 8, b: 26 }},
    paper_bgcolor: "#fff", plot_bgcolor: "#fff",
    font: {{ family: "-apple-system, BlinkMacSystemFont, Segoe UI, Helvetica, Arial, sans-serif", size: 11, color: MUTED }},
    showlegend: false,
    xaxis: {{ type: "date", range: ["2015-01-01", end.toISOString().slice(0, 10)],
              tickvals: years, tickformat: "%Y", showgrid: false, zeroline: false,
              showline: true, linecolor: "#bbb", ticks: "", fixedrange: true }},
    yaxis: {{ showgrid: true, gridcolor: GRID, griddash: "dot", gridwidth: 1,
              zeroline: c.zero, zerolinecolor: "#999", zerolinewidth: 1,
              showline: false, ticks: "", fixedrange: true, tickformat: ",~r", nticks: 6 }},
    hovermode: "x unified",
    hoverlabel: {{ bgcolor: "#fff", bordercolor: "#ddd", font: {{ color: "#1a1a1a", size: 11 }} }},
    shapes, annotations,
  }};
  Plotly.newPlot("plot-" + c.id, data, layout, {{ displayModeBar: false, responsive: true }});
}}
</script>
</body>
</html>
"""


if __name__ == "__main__":
    print(f"wrote {build()}")
