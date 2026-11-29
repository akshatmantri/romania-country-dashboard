"""Fetch every series for the Romania dashboard.

One function per series. Each returns a list of rows (dicts) plus a metadata
dict; `run()` writes data/<name>.csv, updates data/meta.json, and appends one
line to refresh_log.csv. If a source fails, the previous CSV and metadata are
kept untouched and the error is logged.

Standard library only, so the GitHub Action needs no pip install.
"""

from __future__ import annotations

import csv
import io
import json
import sys
import traceback
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date, datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
META_PATH = DATA / "meta.json"
LOG_PATH = ROOT / "refresh_log.csv"

START = "2015-01"
LOCAL_TZ = ZoneInfo("America/Chicago")
USER_AGENT = "romania-dashboard/1.0 (+github actions; daily refresh)"
TIMEOUT = 60

EUROSTAT_API = "https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data"
EUROSTAT_BROWSER = "https://ec.europa.eu/eurostat/databrowser/view/{}/default/table"


# --------------------------------------------------------------------------
# HTTP + source helpers
# --------------------------------------------------------------------------

def http_get(url: str, data: bytes | None = None, headers: dict | None = None) -> bytes:
    h = {"User-Agent": USER_AGENT}
    h.update(headers or {})
    req = urllib.request.Request(url, data=data, headers=h)
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
        return resp.read()


def eurostat_url(dataset: str, **params) -> str:
    return f"{EUROSTAT_API}/{dataset}?{urllib.parse.urlencode(params)}"


def eurostat_series(dataset: str, **params) -> list[tuple[str, float]]:
    """Return [(period, value)] for a query that pins every dimension but time."""
    payload = json.loads(http_get(eurostat_url(dataset, **params)))
    if "error" in payload:
        raise RuntimeError(f"Eurostat {dataset}: {payload['error']}")
    sizes = payload["size"]
    if any(s != 1 for s in sizes[:-1]):
        dims = dict(zip(payload["id"], sizes))
        raise RuntimeError(f"Eurostat {dataset}: query is not a single series {dims}")
    index = payload["dimension"]["time"]["category"]["index"]
    by_pos = {pos: period for period, pos in index.items()}
    out = [(by_pos[int(k)], float(v)) for k, v in payload["value"].items() if v is not None]
    out.sort()
    if not out:
        raise RuntimeError(f"Eurostat {dataset}: no observations returned")
    return out


def quarter_to_date(period: str) -> str:
    """'2026-Q3' -> '2026-07-01' (first day of the quarter, for plotting)."""
    y, q = period.split("-Q")
    return f"{y}-{(int(q) - 1) * 3 + 1:02d}-01"


def month_to_date(period: str) -> str:
    return f"{period}-01"


# --------------------------------------------------------------------------
# Series
# --------------------------------------------------------------------------

INS_PIVOT = "http://statistici.insse.ro:8077/tempo-ins/pivot"
INS_MATRIX = "http://statistici.insse.ro:8077/tempo-ins/matrix/IPC102E"
RO_MONTHS = {
    "ianuarie": 1, "februarie": 2, "martie": 3, "aprilie": 4, "mai": 5, "iunie": 6,
    "iulie": 7, "august": 8, "septembrie": 9, "octombrie": 10, "noiembrie": 11, "decembrie": 12,
}


def fetch_cpi_ins():
    """INS TEMPO matrix IPC102E: CPI, same month of previous year = 100, item TOTAL."""
    meta_json = json.loads(http_get(INS_MATRIX))
    dims = meta_json["dimensionsMap"]
    total = next(o for o in dims[0]["options"] if o["label"].strip() == "TOTAL")
    months = []
    for o in dims[1]["options"]:
        _, mon, yr = o["label"].strip().split()  # "Luna septembrie 2026"
        if int(yr) >= 2015:
            months.append((o["nomItemId"], f"{yr}-{RO_MONTHS[mon]:02d}"))
    unit = dims[2]["options"][0]["nomItemId"]
    enc = f"{total['nomItemId']}:{','.join(str(m[0]) for m in months)}:{unit}"
    body = json.dumps({
        "encQuery": enc, "language": "ro", "matCode": "IPC102E",
        "matMaxDim": meta_json["details"]["matMaxDim"],
        "matRegJ": meta_json["details"]["matRegJ"],
        "matUMSpec": meta_json["details"]["matUMSpec"],
    }).encode()
    text = http_get(INS_PIVOT, data=body, headers={"Content-Type": "application/json"}).decode("utf-8")
    rows = []
    reader = csv.reader(io.StringIO(text), skipinitialspace=True)
    next(reader)  # header
    for rec in reader:
        if len(rec) < 4 or not rec[3].strip():
            continue
        _, mon, yr = rec[1].strip().split()
        idx = float(rec[3])
        rows.append({"date": f"{yr}-{RO_MONTHS[mon]:02d}-01", "value": round(idx - 100, 2)})
    if not rows:
        raise RuntimeError("INS returned no CPI rows")
    rows.sort(key=lambda r: r["date"])
    meta = {
        "title": "Headline inflation",
        "subtitle": "CPI, % change year over year",
        "source_label": "INS; CPI",
        "units": "% year over year",
        "frequency": "monthly",
        "measure": "CPI (national, the BNR's target measure)",
        "source_url": f"{INS_PIVOT} (matrix IPC102E, item TOTAL)",
        "check_url": "http://statistici.insse.ro:8077/tempo-online/#/pages/tables/insse-table  -> search IPC102E",
        "transformation": "INS publishes an index with the same month of the previous year = 100; value = index - 100.",
    }
    return rows, meta


def fetch_cpi_hicp():
    """Fallback if INS has never been fetched: Eurostat HICP annual rate (ECOICOP v2 dataset)."""
    q = dict(geo="RO", coicop18="TOTAL", unit="RCH_A", freq="M", sinceTimePeriod=START)
    obs = eurostat_series("prc_hicp_minr", **q)
    rows = [{"date": month_to_date(p), "value": v} for p, v in obs]
    meta = {
        "title": "Headline inflation (HICP)",
        "subtitle": "HICP, % change year over year (not the BNR's target measure)",
        "source_label": "Eurostat; HICP",
        "units": "% year over year",
        "frequency": "monthly",
        "measure": "HICP (Eurostat harmonised index, differs from the national CPI the BNR targets)",
        "source_url": eurostat_url("prc_hicp_minr", **q),
        "check_url": EUROSTAT_BROWSER.format("prc_hicp_minr"),
        "transformation": "None; Eurostat publishes the annual rate of change directly.",
    }
    return rows, meta


def fetch_cpi():
    """INS CPI. Falls back to HICP only when there is no INS history to keep."""
    try:
        return fetch_cpi_ins()
    except Exception:
        prev = load_meta().get("cpi", {})
        if (DATA / "cpi.csv").exists() and prev.get("source_label", "").startswith("INS"):
            raise  # keep the INS data we already have; run() logs the error
        rows, meta = fetch_cpi_hicp()
        meta["note"] = "INS unreachable on this run; showing Eurostat HICP instead."
        return rows, meta


BIS_CBPOL = "https://stats.bis.org/api/v1/data/WS_CBPOL/D.RO/all"


def fetch_policy_rate():
    """BIS WS_CBPOL daily policy rate for Romania, plus ex-post real rate vs. CPI."""
    url = f"{BIS_CBPOL}?{urllib.parse.urlencode({'startPeriod': START + '-01', 'format': 'csv'})}"
    text = http_get(url).decode("utf-8")
    daily = []
    for rec in csv.DictReader(io.StringIO(text)):
        v = rec["OBS_VALUE"]
        if v and v.lower() != "nan":
            daily.append((rec["TIME_PERIOD"], float(v)))
    if not daily:
        raise RuntimeError("BIS returned no policy-rate observations")
    daily.sort()

    # Month-end policy rate (last observation in each month)
    month_end = {}
    for d, v in daily:
        month_end[d[:7]] = v

    cpi = {r["date"][:7]: float(r["value"]) for r in read_csv("cpi")}
    rows = [{"date": d, "policy_rate": v, "real_rate": ""} for d, v in daily]
    real_rows = []
    for m in sorted(month_end):
        if m in cpi:
            real_rows.append({"date": f"{m}-01", "policy_rate": "",
                              "real_rate": round(month_end[m] - cpi[m], 2)})
    rows = sorted(rows + real_rows, key=lambda r: r["date"])

    cpi_label = load_meta().get("cpi", {}).get("source_label", "INS; CPI")
    meta = {
        "title": "Policy rate",
        "subtitle": "% per year",
        "source_label": f"BIS; BNR; {cpi_label.split('; ')[0]}",
        "units": "% per year",
        "frequency": "daily (policy rate); monthly (real rate)",
        "source_url": url,
        "check_url": "https://data.bis.org/topics/CBPOL  (and bnr.ro monetary policy decisions)",
        "transformation": ("policy_rate: BIS daily series, non-trading days dropped. "
                           "real_rate: month-end policy rate minus CPI inflation (year over year) "
                           "for the same month, i.e. ex-post real rate."),
        "series": {"policy_rate": "Policy rate", "real_rate": "Real rate (minus CPI inflation)"},
        "latest_column": "policy_rate",
    }
    return rows, meta


BNR_DAILY = "https://curs.bnr.ro/nbrfxrates.xml"
BNR_YEAR = "https://curs.bnr.ro/files/xml/years/nbrfxrates{}.xml"


def _parse_bnr(xml_bytes: bytes, currency: str = "USD") -> dict[str, float]:
    root = ET.fromstring(xml_bytes)
    out = {}
    for cube in root.iter():
        if cube.tag.endswith("Cube"):
            for rate in cube:
                if rate.tag.endswith("Rate") and rate.get("currency") == currency:
                    mult = float(rate.get("multiplier", 1))
                    out[cube.get("date")] = float(rate.text) / mult
    return out


def fetch_usdron():
    """BNR reference rate, lei per USD. Yearly archives + today's file.

    Past years are only downloaded if missing from the existing CSV, so the
    daily run fetches one yearly file plus the daily file.
    """
    existing = {r["date"]: float(r["value"]) for r in read_csv("usdron")}
    have_years = {d[:4] for d in existing}
    this_year = date.today().year
    rates = dict(existing)
    for y in range(int(START[:4]), this_year + 1):
        if str(y) in have_years and y < this_year - 1:
            continue
        rates.update(_parse_bnr(http_get(BNR_YEAR.format(y))))
    rates.update(_parse_bnr(http_get(BNR_DAILY)))
    rows = [{"date": d, "value": round(v, 4)} for d, v in sorted(rates.items()) if d >= START]
    meta = {
        "title": "Exchange rate",
        "subtitle": "Lei per dollar (higher = weaker leu)",
        "source_label": "BNR; reference rate",
        "units": "RON per USD",
        "frequency": "daily (business days)",
        "source_url": f"{BNR_DAILY} + {BNR_YEAR.format('YYYY')}",
        "check_url": BNR_DAILY,
        "transformation": "None; USD reference rate as published (divided by multiplier if any).",
    }
    return rows, meta


def fetch_reer():
    q = dict(geo="RO", exch_rt="REER_IC42_CPI", unit="I15", freq="M", sinceTimePeriod=START)
    obs = eurostat_series("ert_eff_ic_m", **q)
    rows = [{"date": month_to_date(p), "value": round(v, 2)} for p, v in obs]
    meta = {
        "title": "Real effective exchange rate",
        "subtitle": "Index, 2015 = 100 (CPI-deflated, 42 partners; higher = stronger leu)",
        "source_label": "Eurostat; REER",
        "units": "index, 2015 = 100",
        "frequency": "monthly",
        "source_url": eurostat_url("ert_eff_ic_m", **q),
        "check_url": EUROSTAT_BROWSER.format("ert_eff_ic_m"),
        "transformation": "None.",
    }
    return rows, meta


def fetch_gdp_growth():
    q = dict(geo="RO", na_item="B1GQ", unit="CLV_PCH_SM", s_adj="SCA", freq="Q",
             sinceTimePeriod="2015-Q1")
    obs = eurostat_series("namq_10_gdp", **q)
    rows = [{"date": quarter_to_date(p), "period": p, "value": v} for p, v in obs]
    meta = {
        "title": "Real GDP growth",
        "subtitle": "% change year over year, seasonally adjusted",
        "source_label": "Eurostat; national accounts",
        "units": "% year over year",
        "frequency": "quarterly",
        "source_url": eurostat_url("namq_10_gdp", **q),
        "check_url": EUROSTAT_BROWSER.format("namq_10_gdp"),
        "transformation": "None; chain-linked volumes, % change vs. same quarter of previous year (SCA).",
    }
    return rows, meta


def fetch_yield_spread():
    """Romania 10y (Maastricht convergence yield) minus US 10y, in basis points.

    Eurostat's convergence-criterion dataset (irt_lt_mcby_m) covers EU members
    only; the US 10-year comes from irt_lt_gby10_m. Both are monthly averages.
    """
    q_ro = dict(geo="RO", int_rt="MCBY", freq="M", sinceTimePeriod=START)
    q_us = dict(geo="US", maturity="Y10", freq="M", sinceTimePeriod=START)
    ro = dict(eurostat_series("irt_lt_mcby_m", **q_ro))
    us = dict(eurostat_series("irt_lt_gby10_m", **q_us))
    rows = []
    for p in sorted(set(ro) & set(us)):
        rows.append({"date": month_to_date(p), "ro_10y": ro[p], "us_10y": round(us[p], 3),
                     "value": round((ro[p] - us[p]) * 100)})
    if not rows:
        raise RuntimeError("No overlapping months between RO and US yields")
    meta = {
        "title": "10-year yield spread vs. US",
        "subtitle": "Romania minus United States, basis points",
        "source_label": "Eurostat; bond yields",
        "units": "basis points",
        "frequency": "monthly (average)",
        "source_url": f"{eurostat_url('irt_lt_mcby_m', **q_ro)}  |  {eurostat_url('irt_lt_gby10_m', **q_us)}",
        "check_url": f"{EUROSTAT_BROWSER.format('irt_lt_mcby_m')}  |  {EUROSTAT_BROWSER.format('irt_lt_gby10_m')}",
        "transformation": "(RO 10y convergence-criterion yield - US 10y government bond yield) x 100. "
                          "Only months present in both series.",
    }
    return rows, meta


# Order matters: policy_rate uses cpi.csv for the real rate.
SERIES = {
    "cpi": fetch_cpi,
    "policy_rate": fetch_policy_rate,
    "usdron": fetch_usdron,
    "reer": fetch_reer,
    "gdp_growth": fetch_gdp_growth,
    "yield_spread": fetch_yield_spread,
}


# --------------------------------------------------------------------------
# Storage
# --------------------------------------------------------------------------

def read_csv(name: str) -> list[dict]:
    p = DATA / f"{name}.csv"
    if not p.exists():
        return []
    with p.open(newline="") as f:
        return list(csv.DictReader(f))


def write_csv(name: str, rows: list[dict]) -> None:
    DATA.mkdir(exist_ok=True)
    fields = list(rows[0].keys())
    tmp = DATA / f"{name}.csv.tmp"
    with tmp.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)
    tmp.replace(DATA / f"{name}.csv")


def load_meta() -> dict:
    if META_PATH.exists():
        return json.loads(META_PATH.read_text())
    return {}


def save_meta(meta: dict) -> None:
    DATA.mkdir(exist_ok=True)
    META_PATH.write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n")


def latest(rows: list[dict], column: str = "value") -> tuple[str, float]:
    for r in reversed(rows):
        if r.get(column) not in ("", None):
            return r["date"], float(r[column])
    raise RuntimeError(f"no non-empty '{column}' values")


def sanity_check(name: str, rows: list[dict]) -> None:
    """Refuse to overwrite good data with an obviously truncated download."""
    if not rows:
        raise RuntimeError("source returned zero rows")
    old = read_csv(name)
    if old and len(rows) < 0.8 * len(old):
        raise RuntimeError(f"only {len(rows)} rows vs {len(old)} previously; keeping old data")


# --------------------------------------------------------------------------
# Run
# --------------------------------------------------------------------------

def run(only: list[str] | None = None) -> int:
    now = datetime.now(timezone.utc)
    meta_all = load_meta()
    results = {}

    for name, fn in SERIES.items():
        if only and name not in only:
            continue
        try:
            rows, meta = fn()
            sanity_check(name, rows)
            col = meta.get("latest_column", "value")
            ld, lv = latest(rows, col)
            write_csv(name, rows)
            meta.update({
                "file": f"data/{name}.csv",
                "latest_date": ld,
                "latest_value": lv,
                "rows": len(rows),
                "last_fetched_utc": now.isoformat(timespec="seconds"),
            })
            if "period" in rows[-1]:
                meta["latest_period"] = next(r["period"] for r in reversed(rows) if r["date"] == ld)
            meta_all[name] = meta
            results[name] = f"ok ({len(rows)} rows, latest {ld})"
            print(f"[ok]    {name:13s} latest {ld} = {lv}")
        except Exception as e:  # keep old data, log the error
            msg = f"{type(e).__name__}: {e}".replace("\n", " ")[:300]
            results[name] = f"error: {msg}"
            if name in meta_all:
                meta_all[name]["last_error"] = {"utc": now.isoformat(timespec="seconds"), "message": msg}
            print(f"[error] {name:13s} {msg}", file=sys.stderr)
            print(f"::warning title=fetch {name} failed::{msg}")
            traceback.print_exc(file=sys.stderr)
        else:
            meta_all[name].pop("last_error", None)

    ok = all(v.startswith("ok") for v in results.values())
    run_info = meta_all.setdefault("_run", {})
    run_info["last_run_utc"] = now.isoformat(timespec="seconds")
    run_info["last_run_ok"] = ok
    run_info["last_run_failures"] = [k for k, v in results.items() if not v.startswith("ok")]
    if ok and not only:
        run_info["last_success_utc"] = now.isoformat(timespec="seconds")
    save_meta(meta_all)
    append_log(now, ok, results)
    return 0


def append_log(now: datetime, ok: bool, results: dict) -> None:
    fields = ["run_utc", "run_local", "status"] + list(SERIES)
    new = not LOG_PATH.exists()
    with LOG_PATH.open("a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        if new:
            w.writeheader()
        local = now.astimezone(LOCAL_TZ)
        row = {
            "run_utc": now.isoformat(timespec="seconds"),
            "run_local": local.strftime("%Y-%m-%d %H:%M %Z"),
            "status": "ok" if ok else "partial" if any(v.startswith("ok") for v in results.values()) else "failed",
        }
        row.update({k: results.get(k, "skipped") for k in SERIES})
        w.writerow(row)


if __name__ == "__main__":
    names = sys.argv[1:]
    unknown = [n for n in names if n not in SERIES]
    if unknown:
        sys.exit(f"Unknown series: {', '.join(unknown)}. Choose from: {', '.join(SERIES)}")
    sys.exit(run(names or None))
