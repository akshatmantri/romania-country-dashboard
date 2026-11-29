# Romania economic dashboard

**Question:** can the National Bank of Romania (BNR) keep the leu stable and get
inflation back to target while Romania runs large budget and current-account
deficits?

A static, two-page dashboard (six charts) rebuilt every day by GitHub Actions
and published to GitHub Pages. Python standard library only, so there's nothing to `pip install`.

## Series and sources

| # | Chart | Source (API) | Frequency | Transformation |
|---|---|---|---|---|
| 1 | Headline inflation (CPI, % y/y) + BNR target band 2.5% ± 1 pt | INS TEMPO, matrix `IPC102E`, item TOTAL | monthly | INS index (same month prior year = 100) − 100 |
| 2 | Policy rate + real rate | BIS `WS_CBPOL` daily, `D.RO` | daily / monthly | Real rate = month-end policy rate − CPI y/y (ex-post) |
| 3 | USD/RON, lei per dollar (higher = weaker leu) | BNR XML: `curs.bnr.ro/nbrfxrates.xml` + yearly `files/xml/years/nbrfxratesYYYY.xml` | daily | none |
| 4 | Real effective exchange rate, 2015 = 100 | Eurostat `ert_eff_ic_m`, `REER_IC42_CPI`, `I15` | monthly | none |
| 5 | Real GDP growth, % y/y, SCA | Eurostat `namq_10_gdp`, `B1GQ`, `CLV_PCH_SM`, `SCA` | quarterly | none |
| 6 | 10-year spread vs. US, bp | Eurostat `irt_lt_mcby_m` (RO) and `irt_lt_gby10_m` (US) | monthly average | (RO − US) × 100 |

Notes from checking the live APIs (Nov 2026):

* **BNR XML moved.** `www.bnr.ro/nbrfxrates.xml` now redirects to the home page.
  The feed and yearly archives are served from `curs.bnr.ro`.
* **INS CPI is used, not HICP.** The INS TEMPO API works without a key. If INS is
  ever unreachable and there is no INS history yet, `fetch.py` falls back to Eurostat
  HICP (`prc_hicp_minr`) and the chart relabels itself "HICP". Once INS data exists, a
  failed INS fetch keeps the old INS data rather than switching measures.
  (Eurostat's old `prc_hicp_manr` stopped in 2025; `prc_hicp_minr` replaced it.)
* **The US 10-year isn't in Eurostat's convergence-yield dataset**, which covers EU
  members only. The US yield comes from Eurostat `irt_lt_gby10_m` instead. Both are
  monthly averages.
* **Policy rate:** the BIS daily series runs a few days behind the BNR's own announcements.
* **Release lags differ:** REER and GDP lag by a few months, and the INS TEMPO table
  can trail the INS press release by a few weeks. Each chart shows its own latest
  observation date in the bottom-right corner.

## Files

```
fetch.py        one function per series -> data/<name>.csv + data/meta.json; appends refresh_log.csv
build.py        data/ -> site/index.html (Plotly.js from a pinned CDN version, data embedded)
verify.py       prints each series' latest value next to its source URL, for checking by hand
streamlit_app.py  optional: serves the same page on Streamlit Community Cloud
requirements.txt  only for the Streamlit app (streamlit)
.streamlit/config.toml  keeps the Streamlit theme white
data/           CSVs + meta.json (units, frequency, source URL, transformation, latest date/value)
refresh_log.csv one line per run: timestamp (UTC and US Central) and ok/error for each series
.github/workflows/refresh.yml   daily schedule + manual trigger
```

**Failure handling:** if a source errors, or returns far fewer rows than last time
(less than 80%), its CSV and metadata stay as they were. The error goes into
`refresh_log.csv` and `meta.json` (`last_error`), shows as a warning in the Actions
run, and the chart gets a "(stale)" tag.
"Last successful refresh" at the top of the page is the most recent run in which
**every** series updated. If the latest run was partial, the page says which series
could not be updated.

Times are shown in US Central time (`America/Chicago`). That means CST in winter
and CDT in summer.

## Run locally

Requires Python 3.9+.

```bash
python3 fetch.py            # all series
python3 fetch.py usdron     # just one (names: cpi policy_rate usdron reer gdp_growth yield_spread)
python3 build.py            # writes site/index.html
python3 verify.py
python3 -m http.server -d site 8000   # then open http://localhost:8000
```

## Set up on GitHub

1. Create a new repository and push this folder to it (the `data/` folder is
   already populated, so the first deployment has data even before the first scheduled run).
2. **Settings → Pages → Build and deployment → Source: GitHub Actions.**
3. **Settings → Actions → General → Workflow permissions:** choose "Read and write
   permissions" so the workflow can commit the refreshed data.
4. Run the workflow once by hand (below). The page URL appears in the run summary
   and under Settings → Pages.

The workflow runs daily at 14:00 UTC, which is 8 AM CST or 9 AM CDT. GitHub may
start scheduled runs a little late, and it pauses schedules in repositories with no
activity for 60 days. The daily data commits count as activity.

## Deploy to Streamlit Community Cloud (optional)

`streamlit_app.py` shows the same page inside Streamlit. It rebuilds the page from the
committed `data/` folder and never fetches from the sources itself. The GitHub Action
stays in charge of refreshing. Each data commit it pushes makes Streamlit Cloud
redeploy, which is what keeps the app current. GitHub Pages and Streamlit can run
side by side from the same repo.

1. Push the repo to GitHub (steps above).
2. Go to [share.streamlit.io](https://share.streamlit.io), sign in with GitHub, and click **Create app**.
3. Choose the repo, branch `main`, and main file `streamlit_app.py`, then click **Deploy**.
   Streamlit installs `requirements.txt` (just `streamlit`) and reads `.streamlit/config.toml`,
   which keeps the theme white even for visitors in dark mode.

To try it locally:

```bash
pip install -r requirements.txt
```

```bash
streamlit run streamlit_app.py
```

Limitations:

* **Fixed frame height.** Streamlit can't size an HTML frame to fit its content, so the
  height is fixed (`PAGE_HEIGHT = 1400` in `streamlit_app.py`). That fits both pages at
  desktop width. On narrow screens, where charts stack one per row, the dashboard
  scrolls inside its frame.
* **Sleeping apps.** Community Cloud puts apps to sleep after a period with no visitors.
  The first visit after that waits for it to wake up. GitHub Pages has no such delay.

## Trigger a refresh manually

* **GitHub website:** Actions → "Refresh dashboard" → **Run workflow**.
* **GitHub CLI:**

  ```bash
  gh workflow run refresh.yml
  ```

* **Locally**, without deploying: run `python3 fetch.py && python3 build.py`.
