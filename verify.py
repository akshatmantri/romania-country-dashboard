"""Print the latest value of every series next to where to check it by hand.

    python verify.py          # from data/meta.json (what the dashboard shows)
"""

import json
from pathlib import Path

META = Path(__file__).resolve().parent / "data" / "meta.json"


def main() -> None:
    meta = json.loads(META.read_text())
    run = meta.pop("_run", {})
    print(f"Last run (UTC): {run.get('last_run_utc')}   last fully successful: {run.get('last_success_utc')}\n")
    for name, m in meta.items():
        period = m.get("latest_period") or m["latest_date"]
        print(f"{m['title']}  [{name}]")
        print(f"  latest      : {m['latest_value']}  ({m['units']})  for {period}")
        if "real_rate" in m.get("series", {}):
            print("  note        : value shown is the policy rate; real rate is in data/policy_rate.csv")
        print(f"  check here  : {m.get('check_url', '')}")
        print(f"  API used    : {m['source_url']}")
        print(f"  transform   : {m['transformation']}")
        if m.get("last_error"):
            print(f"  LAST ERROR  : {m['last_error']['utc']}  {m['last_error']['message']}")
        print()


if __name__ == "__main__":
    main()
