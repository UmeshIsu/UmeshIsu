#!/usr/bin/env python3
"""Render a GitHub contribution line graph (last N days) as a standalone SVG.

Runs in GitHub Actions with the repo's GITHUB_TOKEN, so the profile README
no longer depends on a third-party image server. Standard library only.

Usage:
  python3 scripts/contribution_graph.py --user UmeshIsu --out dist/contribution-graph.svg
"""
import argparse
import datetime as dt
import json
import math
import os
import sys
import urllib.request
from xml.sax.saxutils import escape

QUERY = """
query($login: String!, $from: DateTime!, $to: DateTime!) {
  user(login: $login) {
    name
    login
    contributionsCollection(from: $from, to: $to) {
      contributionCalendar {
        weeks { contributionDays { date contributionCount } }
      }
    }
  }
}
"""

# Colours match the old github-readme-activity-graph settings in the README.
THEME = {
    "bg": "#0d1117",
    "text": "#8b8bf7",
    "line": "#6366f1",
    "point": "#ffffff",
    "grid": "#8b8bf7",
}


def fetch_days(login, token, days):
    today = dt.datetime.now(dt.timezone.utc).date()
    start = today - dt.timedelta(days=days - 1)
    payload = json.dumps({
        "query": QUERY,
        "variables": {
            "login": login,
            "from": f"{start.isoformat()}T00:00:00Z",
            "to": f"{today.isoformat()}T23:59:59Z",
        },
    }).encode()
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=payload,
        headers={
            "Authorization": f"bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": "contribution-graph-action",
        },
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        body = json.load(resp)
    if body.get("errors"):
        raise SystemExit(f"GraphQL error: {body['errors']}")
    user = body["data"]["user"]
    counts = {}
    for week in user["contributionsCollection"]["contributionCalendar"]["weeks"]:
        for day in week["contributionDays"]:
            counts[day["date"]] = day["contributionCount"]
    series = []
    for i in range(days):
        d = start + dt.timedelta(days=i)
        series.append((d, counts.get(d.isoformat(), 0)))
    return (user.get("name") or user["login"]), series


def nice_step(max_value, target_ticks=5):
    if max_value <= 0:
        return 1
    raw = max_value / target_ticks
    magnitude = 10 ** math.floor(math.log10(raw))
    for m in (1, 2, 2.5, 5, 10):
        step = m * magnitude
        if step >= raw:
            return max(1, int(math.ceil(step)))
    return max(1, int(math.ceil(10 * magnitude)))


def render_svg(name, series, theme=THEME):
    width, height = 1200, 420
    left, right, top, bottom = 80, 40, 80, 70
    plot_w = width - left - right
    plot_h = height - top - bottom

    max_count = max((c for _, c in series), default=0)
    step = nice_step(max_count)
    y_max = max(step, int(math.ceil(max_count / step)) * step)
    n = len(series)

    def x_at(i):
        return left + (plot_w * i / (n - 1) if n > 1 else plot_w / 2)

    def y_at(v):
        return top + plot_h - (plot_h * v / y_max)

    out = []
    title = f"{name}'s Contribution Graph"
    out.append(
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" role="img" aria-label="{escape(title)}">'
    )
    out.append(f"<title>{escape(title)}</title>")
    out.append(
        "<style>text{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',"
        "Helvetica,Arial,sans-serif;fill:" + theme["text"] + "}"
        ".t{font-size:24px;font-weight:600}.a{font-size:13px}.l{font-size:14px}"
        "</style>"
    )
    out.append(f'<rect width="100%" height="100%" rx="6" fill="{theme["bg"]}"/>')
    out.append(f'<text class="t" x="{width / 2}" y="42" text-anchor="middle">{escape(title)}</text>')

    # Horizontal grid lines and y-axis labels
    v = 0
    while v <= y_max:
        y = y_at(v)
        out.append(
            f'<line x1="{left}" y1="{y:.1f}" x2="{width - right}" y2="{y:.1f}" '
            f'stroke="{theme["grid"]}" stroke-opacity="0.15" stroke-width="1"/>'
        )
        out.append(f'<text class="a" x="{left - 12}" y="{y + 4:.1f}" text-anchor="end">{v}</text>')
        v += step

    # X-axis labels (day of month)
    for i, (d, _) in enumerate(series):
        out.append(
            f'<text class="a" x="{x_at(i):.1f}" y="{top + plot_h + 22}" '
            f'text-anchor="middle">{d.day}</text>'
        )

    # Axis titles
    out.append(f'<text class="l" x="{left + plot_w / 2}" y="{height - 14}" text-anchor="middle">Days</text>')
    out.append(
        f'<text class="l" x="22" y="{top + plot_h / 2}" text-anchor="middle" '
        f'transform="rotate(-90 22 {top + plot_h / 2})">Contributions</text>'
    )

    # Line and points
    pts = " ".join(f"{x_at(i):.1f},{y_at(c):.1f}" for i, (_, c) in enumerate(series))
    out.append(
        f'<polyline points="{pts}" fill="none" stroke="{theme["line"]}" '
        f'stroke-width="3" stroke-linejoin="round" stroke-linecap="round"/>'
    )
    for i, (d, c) in enumerate(series):
        out.append(
            f'<circle cx="{x_at(i):.1f}" cy="{y_at(c):.1f}" r="4" fill="{theme["point"]}">'
            f"<title>{d.isoformat()}: {c} contribution{'s' if c != 1 else ''}</title></circle>"
        )

    out.append("</svg>")
    return "\n".join(out) + "\n"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--user", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--days", type=int, default=31)
    args = parser.parse_args()

    token = os.environ.get("GITHUB_TOKEN")
    if not token:
        sys.exit("GITHUB_TOKEN is not set")

    name, series = fetch_days(args.user, token, args.days)
    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        f.write(render_svg(name, series))
    print(f"Wrote {args.out} ({sum(c for _, c in series)} contributions in {args.days} days)")


if __name__ == "__main__":
    main()
