"""Compare complete local reporting periods without contacting any providers."""
import argparse
import csv
import hashlib
import datetime as dt
import io
import json
import math
import re
import sys
from collections import defaultdict
from pathlib import Path

INPUTS = Path(__file__).resolve().parent / "inputs"
COMMON = ["brand", "segment", "start", "end"]
HEADERS = {
    "search": COMMON + ["property", "page", "query", "impressions", "clicks", "position"],
    "social": COMMON + ["platform", "account", "content", "reach", "nonfollower_reach",
                        "views", "search_views", "watch_minutes", "inquiries"],
}
MINIMUM = {"search": 200, "facebook": 100, "youtube": 100}
DAYS = 28
MAX_COUNT = 10**12


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def number(value, decimal=False):
    if value == "":
        return None
    pattern = r"[0-9]{1,13}(?:\.[0-9]{1,6})?" if decimal else r"[0-9]{1,13}"
    require(re.fullmatch(pattern, value), "invalid numeric field")
    result = float(value) if decimal else int(value)
    require(result <= MAX_COUNT, "numeric field outside allowed range")
    return result


def percentage(count, total):
    return 100 * count / total if total and count is not None else None


def wilson(count, total):
    """Approximate 95% interval under a binomial sampling model."""
    if count is None or not total:
        return None
    p = count / total
    z = 1.96
    mid = p + z*z / (2*total)
    margin = z * math.sqrt((p*(1-p) + z*z/(4*total)) / total)
    return [round(min(100, max(0, 100*(mid + sign*margin)/(1 + z*z/total))), 4)
            for sign in (-1, 1)]


def scope(row, kind):
    fields = ["brand", "segment"] + (["property"] if kind == "search" else
                                     ["platform", "account", "content"])
    for k in fields:
        require(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}", row[k]), "invalid dimension")
    dims = {k: row[k] for k in fields}
    if kind == "search":
        page = row["page"]
        require(page.startswith("/") and not page.startswith("//") and len(page) <= 512
                and not re.search(r"[\s?#\\]", page) and ".." not in page.split("/"), "invalid page path")
        query = " ".join(row["query"].casefold().split())
        require(0 < len(query) <= 512, "missing or oversized query")
        dims.update(page=page, query_id=hashlib.sha256(query.encode()).hexdigest())
    else:
        require(row["platform"] in ("facebook", "youtube"), "unsupported platform")
    return tuple(dims.items())


def metrics(row, kind):
    if kind == "search":
        n, c = number(row["impressions"]), number(row["clicks"])
        pos = number(row["position"], True)
        require(n is not None and (c is None or c <= n), "invalid impressions or clicks")
        require(pos is None or (n and 1 <= pos <= 1000), "invalid position")
        return dict(impressions=n, clicks=c, position=pos, ctr_pct=percentage(c, n))
    inquiries = number(row["inquiries"])
    if row["platform"] == "facebook":
        require(not any(row[k] for k in ("views", "search_views", "watch_minutes")), "mixed platform fields")
        n, other = number(row["reach"]), number(row["nonfollower_reach"])
        require(n is not None and (other is None or other <= n), "invalid reach")
        return dict(reach=n, nonfollower_reach=other,
                    nonfollower_pct=percentage(other, n), inquiries=inquiries)
    require(not row["reach"] and not row["nonfollower_reach"], "mixed platform fields")
    views, search = number(row["views"]), number(row["search_views"])
    watch = number(row["watch_minutes"], True)
    require(views is not None and (search is None or search <= views), "invalid views")
    require(views or not watch, "positive watch time without views")
    return dict(views=views, search_views=search, search_pct=percentage(search, views),
                watch_minutes=watch, inquiries=inquiries)


def rounded(x):
    return round(x, 6) if isinstance(x, float) else x


def compare(key, series, today):
    dims = dict(key)
    platform = dims.get("platform", "search")
    base = {"facebook": "reach", "youtube": "views", "search": "impressions"}[platform]
    result = dict(scope=dims, observations=len(series), state="unpaired", pairs=[])
    dates = sorted(series)
    for i in range(1, len(dates)):
        start, newer = dates[i-1:i+1]
        require((newer - start).days == DAYS, "overlap or gap between windows")
        a, b = series[start], series[newer]
        end = newer + dt.timedelta(days=DAYS-1)
        enough = min(a[base], b[base]) >= MINIMUM[platform]
        complete = any(a[k] is not None and b[k] is not None for k in a if k != base)
        state = "below_threshold" if not enough else "compared" if complete else "exposure_only"
        values = {}
        for metric in a:
            x, y = a[metric], b[metric]
            delta = y - x if enough and x is not None and y is not None else None
            values[metric] = dict(before=rounded(x), after=rounded(y), delta=rounded(delta))
        if platform == "search":
            values["ctr_pct"]["intervals_95_pct"] = [wilson(p["clicks"], p["impressions"]) for p in (a, b)]
        result["pairs"].append(dict(before_start=str(start), before_end=str(newer-dt.timedelta(days=1)),
                                    after_start=str(newer), after_end=str(end), state=state,
                                    age_days=(today-end).days, metrics=values))
        result["state"] = state
    if len(dates) == 1:
        result["single"] = dict(start=str(dates[0]), metrics={k: rounded(v) for k,v in series[dates[0]].items()})
    return result


def analyze(text, kind, today):
    reader = csv.DictReader(io.StringIO(text, newline=""), strict=True)
    require(reader.fieldnames == HEADERS[kind], "unexpected CSV header")
    groups = defaultdict(dict)
    count = duplicates = 0
    for row in reader:
        count += 1
        require(count <= 50000, "row limit exceeded")
        require(None not in row and None not in row.values(), "wrong column count")
        require(all(v == v.strip() and not re.search(r"[\x00-\x1f\x7f]", v)
                    for v in row.values()), "invalid whitespace or control characters")
        try:
            start, end = [dt.date.fromisoformat(row[k]) for k in ("start", "end")]
        except ValueError:
            raise ValueError("invalid date") from None
        require(str(start) == row["start"] and str(end) == row["end"], "use YYYY-MM-DD")
        require(end < today and (end-start).days == DAYS-1, "expected 28 complete past days")
        series = groups[scope(row, kind)]
        value = metrics(row, kind)
        if start in series:
            require(series[start] == value, "conflicting duplicate")
            duplicates += 1
        series[start] = value
    records = [compare(key, groups[key], today) for key in sorted(groups)]
    pairs = [p for r in records for p in r["pairs"]]
    eligible = sum(p["state"] == "compared" for p in pairs)
    state = "empty" if not records else "compared" if eligible else "held"
    return dict(state=state, rows=count, duplicates=duplicates, series=records,
                pairs=len(pairs), compared=eligible, unpaired=sum(r["observations"] == 1 for r in records))


def read(kind, path, today):
    if path is None:
        path = INPUTS / ("visibility-" + kind + ".csv")
        if not path.exists():
            return {"state": "unavailable"}
    require(path.suffix.lower() == ".csv" and path.is_file() and not path.is_symlink(), "expected regular local CSV")
    with path.open("rb") as stream:
        data = stream.read(16 * 1024 * 1024 + 1)
    require(len(data) <= 16 * 1024 * 1024, "CSV exceeds 16 MiB")
    result = analyze(data.decode("utf-8-sig"), kind, today)
    result["sha256"] = hashlib.sha256(data).hexdigest()
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, prog="openseo-local visibility")
    parser.add_argument("--template", choices=HEADERS, help="print an empty CSV header and exit")
    for kind in HEADERS:
        parser.add_argument("--" + kind, type=Path, metavar="CSV", help="local UTF-8 " + kind + " window export")
    args = parser.parse_args(argv)
    if args.template:
        if args.search or args.social:
            parser.error("choose a template or input files")
        print(",".join(HEADERS[args.template]))
        return 0
    today = dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).date()
    out = dict(mode="offline", as_of_manila=str(today), period_days=DAYS, minimum_per_window=MINIMUM,
               caveats=["Historical per-scope differences only. No attribution or prediction.",
                        "Missing is null. Deltas are later minus earlier. Rate changes use percentage points.",
                        "CTR intervals assume independent impressions. Repeat users and reporting gaps can bias them.",
                        "Positions are supplied averages. A lower numeric position is closer to first place."])
    for kind in HEADERS:
        if (args.search or args.social) and getattr(args, kind) is None:
            out[kind] = {"state": "not_requested"}
            continue
        try:
            out[kind] = read(kind, getattr(args, kind), today)
        except (OSError, UnicodeError, csv.Error):
            out[kind] = dict(state="invalid", reason="unreadable or malformed local CSV")
        except ValueError as exc:
            out[kind] = dict(state="invalid", reason=str(exc))
    print(json.dumps(out, ensure_ascii=False, indent=2, allow_nan=False))
    return 2 if any(out[k]["state"] == "invalid" for k in HEADERS) else 0


if __name__ == "__main__":
    sys.exit(main())
