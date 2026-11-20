"""Fetch research metrics from the OpenAlex API and store them as data/metrics.json.

Run by the scheduled GitHub Action (.github/workflows/update-metrics.yml), or
locally:  python tools/update_metrics.py

Uses only the Python standard library. Optional environment variables:
  OPENALEX_API_KEY  - OpenAlex API key (raises rate limits)
  OPENALEX_MAILTO   - contact email for OpenAlex's "polite pool"

The file is only rewritten when the metrics themselves change, so the
"updated" timestamp marks the last real change and the workflow does not
create empty commits.
"""

import json
import os
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

AUTHOR_ID = "A5117134530"  # https://openalex.org/A5117134530
OUT = Path(__file__).resolve().parent.parent / "data" / "metrics.json"


def fetch_author() -> dict:
    params = {}
    if os.environ.get("OPENALEX_API_KEY"):
        params["api_key"] = os.environ["OPENALEX_API_KEY"]
    if os.environ.get("OPENALEX_MAILTO"):
        params["mailto"] = os.environ["OPENALEX_MAILTO"]
    url = f"https://api.openalex.org/authors/{AUTHOR_ID}"
    if params:
        url += "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": "personal-website-metrics/1.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.load(resp)


def build_metrics(author: dict) -> dict:
    stats = author.get("summary_stats") or {}
    by_year = sorted(
        (
            {"year": y["year"], "works": y.get("works_count", 0), "citations": y.get("cited_by_count", 0)}
            for y in author.get("counts_by_year") or []
        ),
        key=lambda y: y["year"],
    )
    return {
        "source": "OpenAlex",
        "profile": f"https://openalex.org/{AUTHOR_ID}",
        "works": author.get("works_count", 0),
        "citations": author.get("cited_by_count", 0),
        "h_index": stats.get("h_index", 0),
        "i10_index": stats.get("i10_index", 0),
        "mean_citedness_2yr": round(stats.get("2yr_mean_citedness", 0.0), 2),
        "by_year": by_year,
    }


def main() -> int:
    try:
        metrics = build_metrics(fetch_author())
    except Exception as exc:  # keep the previous file on any API/network error
        print(f"OpenAlex request failed, keeping existing metrics: {exc}", file=sys.stderr)
        return 1

    if OUT.exists():
        old = json.loads(OUT.read_text(encoding="utf-8"))
        old.pop("updated", None)
        if old == metrics:
            print("Metrics unchanged.")
            return 0

    metrics = {"updated": datetime.now(timezone.utc).strftime("%Y-%m-%d"), **metrics}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(metrics, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {OUT}: {metrics['works']} works, {metrics['citations']} citations, h-index {metrics['h_index']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
