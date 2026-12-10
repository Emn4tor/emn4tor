#!/usr/bin/env python3
"""Render the profile README cards (assets/*.svg) from the GitHub GraphQL API.

Stdlib only, so the workflow needs no installs.

    GH_TOKEN=... python scripts/generate.py          # fetch + render
    python scripts/generate.py --fixture data.json   # render from saved data
    python scripts/generate.py --dump data.json      # fetch, save, render

GITHUB_TOKEN only sees public data. A fine-grained PAT stored as STATS_TOKEN
(read access to your repos) adds private repos to the language mix and private
contributions to the counts (if "private contributions" is on in your profile).
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import os
import sys
import urllib.request
from collections import Counter, defaultdict
from pathlib import Path
from xml.sax.saxutils import escape

# ── config ─────────────────────────────────────────────────────────────────────

LOGIN = "Emn4tor"
NAME = "Emil"
OUT = Path(__file__).resolve().parent.parent / "assets"

# Repos shown as cards: (owner/name, small tag or None)
FEATURED = [
    ("Emn4tor/Seal", None),
    ("jojo2k7/atoll", "co-developer"),
]

# Lines printed by `cat now.md` in the hero terminal. Keep each under ~80 chars.
NOW = [
    "a DAW in Rust · a dynamic island for KDE · E2EE peer-to-peer chat",
]
TAGLINE = "full-stack dev from Berlin-Brandenburg, DE"

# Languages that say nothing about what you write.
IGNORE_LANGS = {"HTML", "CSS", "SCSS", "Makefile", "Shell", "Batchfile", "Dockerfile",
                "PowerShell", "mcfunction", "Procfile", "Nix", "CMake", "TeX"}
# Language weight halves every HALF_LIFE months since the repo's last push.
HALF_LIFE_MONTHS = 6

THEMES = {
    "dark": dict(bg="#0d1117", panel="#161b22", border="#30363d", text="#e6edf3",
                 muted="#8b949e", faint="#21262d", a1="#a855f7", a2="#ec4899"),
    "light": dict(bg="#ffffff", panel="#f6f8fa", border="#d0d7de", text="#1f2328",
                  muted="#656d76", faint="#eaeef2", a1="#8b2cf5", a2="#db2777"),
}

SANS = "-apple-system, BlinkMacSystemFont, 'Segoe UI', 'Noto Sans', Helvetica, Arial, sans-serif"
MONO = "'JetBrains Mono', ui-monospace, SFMono-Regular, 'SF Mono', Menlo, Consolas, 'Liberation Mono', monospace"

# ── data ───────────────────────────────────────────────────────────────────────

API = "https://api.github.com/graphql"


def gql(token: str, query: str, **variables) -> dict:
    req = urllib.request.Request(
        API,
        data=json.dumps({"query": query, "variables": variables}).encode(),
        headers={"Authorization": f"bearer {token}", "User-Agent": "profile-readme-cards"},
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        body = json.load(r)
    if body.get("errors"):
        raise SystemExit(f"GraphQL error: {body['errors']}")
    return body["data"]


Q_USER = """
query($login: String!, $cursor: String) {
  user(login: $login) {
    login name createdAt
    followers { totalCount }
    pullRequests { totalCount }
    issues { totalCount }
    repositoriesContributedTo(includeUserRepositories: false,
      contributionTypes: [COMMIT, PULL_REQUEST, ISSUE, REPOSITORY]) { totalCount }
    repositories(first: 100, after: $cursor, ownerAffiliations: OWNER, isFork: false,
                 orderBy: {field: PUSHED_AT, direction: DESC}) {
      pageInfo { hasNextPage endCursor }
      nodes {
        name isPrivate pushedAt stargazerCount forkCount
        languages(first: 12, orderBy: {field: SIZE, direction: DESC}) {
          edges { size node { name color } }
        }
      }
    }
  }
}"""

Q_CAL = """
query($login: String!, $from: DateTime!, $to: DateTime!) {
  user(login: $login) {
    contributionsCollection(from: $from, to: $to) {
      totalCommitContributions
      contributionCalendar { weeks { contributionDays { date contributionCount } } }
    }
  }
}"""

Q_REPO = """
query($owner: String!, $name: String!) {
  repository(owner: $owner, name: $name) {
    nameWithOwner description stargazerCount forkCount
    primaryLanguage { name color }
  }
}"""


def no_dashes(text: str) -> str:
    """Swap em dashes for commas so no card shows one."""
    return text.replace(" \u2014 ", ", ").replace("\u2014", ", ")


def iso(d: dt.datetime) -> str:
    return d.strftime("%Y-%m-%dT%H:%M:%SZ")


def fetch(token: str) -> dict:
    repos, cursor, user = [], None, None
    while True:
        user = gql(token, Q_USER, login=LOGIN, cursor=cursor)["user"]
        page = user["repositories"]
        for n in page["nodes"]:
            repos.append({
                "name": n["name"], "private": n["isPrivate"], "pushed_at": n["pushedAt"],
                "stars": n["stargazerCount"], "forks": n["forkCount"],
                "langs": {e["node"]["name"]: [e["size"], e["node"]["color"]]
                          for e in n["languages"]["edges"]},
            })
        if not page["pageInfo"]["hasNextPage"]:
            break
        cursor = page["pageInfo"]["endCursor"]

    now = dt.datetime.now(dt.timezone.utc)
    created = dt.datetime.fromisoformat(user["createdAt"].replace("Z", "+00:00"))

    days: dict[str, int] = {}
    for year in range(created.year, now.year + 1):
        start = max(created, dt.datetime(year, 1, 1, tzinfo=dt.timezone.utc))
        end = min(now, dt.datetime(year, 12, 31, 23, 59, 59, tzinfo=dt.timezone.utc))
        cc = gql(token, Q_CAL, login=LOGIN, **{"from": iso(start), "to": iso(end)})
        for w in cc["user"]["contributionsCollection"]["contributionCalendar"]["weeks"]:
            for d in w["contributionDays"]:
                days[d["date"]] = d["contributionCount"]

    last = gql(token, Q_CAL, login=LOGIN, **{"from": iso(now - dt.timedelta(days=364)), "to": iso(now)})
    commits_year = last["user"]["contributionsCollection"]["totalCommitContributions"]

    featured = []
    for full, tag in FEATURED:
        owner, name = full.split("/")
        r = gql(token, Q_REPO, owner=owner, name=name)["repository"]
        if not r:
            print(f"warning: featured repo {full} not visible, skipped", file=sys.stderr)
            continue
        lang = r["primaryLanguage"] or {}
        featured.append({
            "name": r["nameWithOwner"], "description": no_dashes(r["description"] or ""),
            "stars": r["stargazerCount"], "forks": r["forkCount"],
            "lang": lang.get("name"), "lang_color": lang.get("color"), "tag": tag,
        })

    return {
        "login": user["login"], "name": user["name"], "created": user["createdAt"][:10],
        "followers": user["followers"]["totalCount"],
        "prs": user["pullRequests"]["totalCount"], "issues": user["issues"]["totalCount"],
        "contributed_to": user["repositoriesContributedTo"]["totalCount"],
        "commits_year": commits_year,
        "days": sorted(days.items()), "repos": repos, "featured": featured,
        "generated": now.date().isoformat(),
    }


# ── stats ──────────────────────────────────────────────────────────────────────

def derive(data: dict) -> dict:
    today = dt.date.fromisoformat(data["generated"])
    days = [(dt.date.fromisoformat(d), c) for d, c in data["days"] if dt.date.fromisoformat(d) <= today]
    counts = dict(days)

    # last 52 full-or-partial weeks, Sunday-started like GitHub's calendar
    start = today - dt.timedelta(days=(today.weekday() + 1) % 7) - dt.timedelta(weeks=51)
    weeks = []
    for w in range(52):
        ws = start + dt.timedelta(weeks=w)
        weeks.append((ws, sum(counts.get(ws + dt.timedelta(days=i), 0) for i in range(7))))

    year_from = today - dt.timedelta(days=364)
    year_days = [(d, c) for d, c in days if d >= year_from]
    year_total = sum(c for _, c in year_days)

    weekday = [0] * 7  # Mon..Sun
    for d, c in year_days:
        weekday[d.weekday()] += c

    # streaks: today with zero doesn't break the streak yet
    longest, run, run_start, best_span = 0, 0, None, (None, None)
    for d, c in days:
        if c > 0:
            run_start = d if run == 0 else run_start
            run += 1
            if run > longest:
                longest, best_span = run, (run_start, d)
        else:
            run = 0
    cur, d = 0, today
    if counts.get(d, 0) == 0:
        d -= dt.timedelta(days=1)
    cur_end = d
    while counts.get(d, 0) > 0:
        cur += 1
        d -= dt.timedelta(days=1)
    cur_span = (d + dt.timedelta(days=1), cur_end) if cur else (None, None)

    best_day = max(year_days, key=lambda x: x[1], default=(today, 0))

    # languages, weighted toward recent pushes
    lang_w, lang_color = Counter(), {}
    for r in data["repos"]:
        pushed = dt.date.fromisoformat(r["pushed_at"][:10])
        months = max(0.0, (today - pushed).days / 30.4)
        weight = 0.5 ** (months / HALF_LIFE_MONTHS)
        for name, (size, color) in r["langs"].items():
            if name in IGNORE_LANGS:
                continue
            lang_w[name] += size * weight
            lang_color[name] = color or "#8b949e"
    total = sum(lang_w.values()) or 1
    langs = [(n, w / total, lang_color[n]) for n, w in lang_w.most_common()]
    if len(langs) > 8:
        rest = sum(p for _, p, _ in langs[7:])
        langs = langs[:7] + [("Other", rest, "#6e7681")]

    public = [r for r in data["repos"] if not r["private"]]
    return {
        "today": today, "weeks": weeks, "year_total": year_total,
        "all_time": sum(c for _, c in days), "since": data["created"][:4],
        "weekday": weekday, "current": cur, "cur_span": cur_span,
        "longest": longest, "best_span": best_span, "best_day": best_day,
        "langs": langs, "stars": sum(r["stars"] for r in public), "repos": len(public),
    }


# ── svg helpers ────────────────────────────────────────────────────────────────

def fmt(n: int | float) -> str:
    n = int(round(n))
    if n >= 10000:
        return f"{n / 1000:.1f}k".replace(".0k", "k")
    return f"{n:,}"


def short(d: dt.date | None) -> str:
    return d.strftime("%b %-d") if d else ""


def span(a: dt.date | None, b: dt.date | None) -> str:
    if not a:
        return "start one today"
    if a == b:
        return short(a)
    if a.year != b.year:
        return f"{a.strftime('%b %-d %Y')} – {b.strftime('%b %-d %Y')}"
    return f"{short(a)} – {short(b)}"


def grow(attr: str, final: float, delay: float, dur: float = 0.7, start: float = 0) -> str:
    """Animate attr from `start` to `final` after `delay`. The element's static
    attribute holds the final value, so renderers without SMIL show the end state."""
    total = delay + dur
    k = delay / total
    return (f'<animate attributeName="{attr}" dur="{total:.3f}s" fill="freeze" '
            f'values="{start};{start};{final}" keyTimes="0;{k:.4f};1" '
            f'calcMode="spline" keySplines="0 0 1 1;0.2 0.8 0.2 1"/>')


def fade(delay: float, dur: float = 0.35) -> str:
    return grow("opacity", 1, delay, dur)


def svg(w: int, h: int, t: dict, body: str, label: str) -> str:
    return f"""<svg xmlns="http://www.w3.org/2000/svg" xml:space="preserve" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-label="{escape(label)}">
<title>{escape(label)}</title>
<defs>
  <linearGradient id="g" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="{t['a1']}"/><stop offset="1" stop-color="{t['a2']}"/></linearGradient>
  <linearGradient id="gv" x1="0" y1="1" x2="0" y2="0"><stop offset="0" stop-color="{t['a1']}"/><stop offset="1" stop-color="{t['a2']}"/></linearGradient>
</defs>
<style>
  text {{ font-family: {SANS}; fill: {t['text']}; white-space: pre; }}
  .mono {{ font-family: {MONO}; }}
  .muted {{ fill: {t['muted']}; }}
  .cap {{ font-size: 11px; letter-spacing: 1.2px; fill: {t['muted']}; text-transform: uppercase; }}
  .h {{ font-family: {MONO}; font-size: 13px; fill: {t['muted']}; }}
  .b {{ font-weight: 700; }}
</style>
<rect x="0.5" y="0.5" width="{w - 1}" height="{h - 1}" rx="12" fill="{t['bg']}" stroke="{t['border']}"/>
{body}
</svg>
"""


def heading(x: int, y: int, label: str) -> str:
    return (f'<rect x="{x}" y="{y - 9}" width="8" height="8" rx="2" fill="url(#g)" transform="rotate(45 {x + 4} {y - 5})"/>'
            f'<text x="{x + 16}" y="{y}" class="h">{escape(label)}</text>')


# ── cards ──────────────────────────────────────────────────────────────────────

def card_hero(s: dict, data: dict, t: dict) -> str:
    W, H = 840, 236
    streak = f"🔥 {s['current']}-day streak" if s["current"] >= 2 else f"best streak {s['longest']} days"
    lines = [
        ("cmd", "whoami"),
        ("out", [(NAME, "b"), (f" · {LOGIN}", "a1"), (f" · {TAGLINE}", "muted")]),
        ("cmd", "cat now.md"),
        *[("out", [(n, "")]) for n in NOW],
        ("cmd", "stats --last 12mo"),
        ("out", [(f"{fmt(s['year_total'])} contributions", "b"),
                 (f" · {streak} · {fmt(s['all_time'])} all-time since {s['since']}", "muted")]),
        ("cursor", ""),
    ]
    out = [
        f'<path d="M1 12.5 A11.5 11.5 0 0 1 12.5 1 H{W - 12.5} A11.5 11.5 0 0 1 {W - 1} 12.5 V36 H1 Z" fill="{t["panel"]}"/>',
        f'<line x1="1" y1="36" x2="{W - 1}" y2="36" stroke="{t["border"]}"/>',
        *[f'<circle cx="{22 + i * 20}" cy="18.5" r="6" fill="{c}"/>' for i, c in enumerate(("#ff5f57", "#febc2e", "#28c840"))],
        f'<text x="{W / 2}" y="23" text-anchor="middle" class="mono muted" font-size="12">emil@eattherich: ~</text>',
    ]
    y, tm, cw = 70, 0.4, 8.6
    for i, (kind, content) in enumerate(lines):
        if kind in ("cmd", "cursor"):
            out.append(f'<g opacity="1">{fade(tm, 0.05)}<text x="28" y="{y}" class="mono" font-size="14" fill="url(#g)" style="fill:url(#g)">❯</text></g>')
            if kind == "cmd":
                width = len(content) * cw + 12
                dur = 0.05 * len(content)
                out.append(f'<clipPath id="c{i}"><rect x="46" y="{y - 16}" height="22" width="{width:.0f}">{grow("width", round(width), tm + 0.25, dur)}</rect></clipPath>')
                out.append(f'<text x="46" y="{y}" class="mono" font-size="14" clip-path="url(#c{i})">{escape(content)}</text>')
                tm += 0.25 + dur + 0.3
            else:
                out.append(f'<rect x="46" y="{y - 14}" width="9" height="18" fill="{t["a1"]}" opacity="0">'
                           f'<animate attributeName="opacity" values="0;1;1;0" keyTimes="0;0.01;0.5;0.51" dur="1.1s" begin="{tm:.2f}s" repeatCount="indefinite"/></rect>')
        else:
            spans = []
            for text, cls in content:
                if cls == "a1":
                    spans.append(f'<tspan style="fill:{t["a1"]}">{escape(text)}</tspan>')
                elif cls == "muted":
                    spans.append(f'<tspan class="muted">{escape(text)}</tspan>')
                elif cls == "b":
                    spans.append(f'<tspan class="b">{escape(text)}</tspan>')
                else:
                    spans.append(escape(text))
            out.append(f'<g opacity="1">{fade(tm, 0.25)}<text x="46" y="{y}" class="mono" font-size="14">{"".join(spans)}</text></g>')
            tm += 0.35
        y += 24
    return svg(W, H, t, "\n".join(out), f"{LOGIN}: {TAGLINE}")


def card_overview(s: dict, data: dict, t: dict) -> str:
    W, H = 840, 290
    o = [heading(28, 40, "github activity"),
         f'<text x="{W - 28}" y="40" text-anchor="end" class="h">updated {s["today"].strftime("%-d %b %Y")}</text>']

    # left: headline number
    o.append('<text x="28" y="96" class="cap">contributions · last 12 months</text>')
    o.append(f'<text x="26" y="152" font-size="54" class="b" style="fill:url(#g)" letter-spacing="-1">{fmt(s["year_total"])}</text>')
    o.append(f'<text x="28" y="182" font-size="13" class="muted">{fmt(s["all_time"])} all-time · on GitHub since {s["since"]}</text>')

    # right: weekly bars
    x0, x1, top, base = 340, W - 28, 76, 180
    weeks = s["weeks"]
    peak = max((c for _, c in weeks), default=0) or 1
    step = (x1 - x0) / len(weeks)
    bw = step * 0.66
    o.append(f'<text x="{x1}" y="62" text-anchor="end" font-size="11" class="muted">weekly · peak {fmt(peak)}</text>')
    o.append(f'<line x1="{x0}" y1="{base + 0.5}" x2="{x1}" y2="{base + 0.5}" stroke="{t["faint"]}"/>')
    last_month = None
    for i, (ws, c) in enumerate(weeks):
        x = x0 + i * step
        if c == 0:
            o.append(f'<rect x="{x:.1f}" y="{base - 2}" width="{bw:.1f}" height="2" rx="1" fill="{t["faint"]}"/>')
        else:
            h = max(3.0, (math.sqrt(c) / math.sqrt(peak)) * (base - top))
            d = 0.15 + i * 0.014
            o.append(f'<rect x="{x:.1f}" y="{base - h:.1f}" width="{bw:.1f}" height="{h:.1f}" rx="{min(2, bw / 2):.1f}" fill="url(#gv)">'
                     f'{grow("height", round(h, 1), d)}{grow("y", round(base - h, 1), d, start=base)}<title>week of {short(ws)}: {c}</title></rect>')
        m = (ws + dt.timedelta(days=6)).month
        if m != last_month and i < len(weeks) - 2:
            if last_month is not None:
                o.append(f'<text x="{x:.1f}" y="{base + 18}" font-size="10" class="muted">{(ws + dt.timedelta(days=6)).strftime("%b")}</text>')
            last_month = m

    # bottom strip
    o.append(f'<line x1="28" y1="216.5" x2="{W - 28}" y2="216.5" stroke="{t["faint"]}"/>')
    cells = [(s["commits"], "commits · 12 mo"), (data["prs"], "pull requests"), (data["issues"], "issues"),
             (s["stars"], "stars earned"), (s["repos"], "public repos"), (data["contributed_to"], "contributed to")]
    cw = (W - 56) / len(cells)
    for i, (v, label) in enumerate(cells):
        x = 28 + i * cw
        if i:
            o.append(f'<line x1="{x:.1f}" y1="232" x2="{x:.1f}" y2="270" stroke="{t["faint"]}"/>')
        o.append(f'<g opacity="1">{fade(0.9 + i * 0.08)}'
                 f'<text x="{x + cw / 2:.1f}" y="252" text-anchor="middle" font-size="20" class="b">{fmt(v)}</text>'
                 f'<text x="{x + cw / 2:.1f}" y="271" text-anchor="middle" class="cap" font-size="10" letter-spacing="1">{label}</text></g>')
    return svg(W, H, t, "\n".join(o), f"{fmt(s['year_total'])} contributions in the last 12 months")


def card_streak(s: dict, t: dict) -> str:
    W, H = 413, 210
    days = "MTWTFSS"
    names = ["Mondays", "Tuesdays", "Wednesdays", "Thursdays", "Fridays", "Saturdays", "Sundays"]
    wd = s["weekday"]
    top = max(range(7), key=lambda i: wd[i]) if any(wd) else None
    o = [heading(24, 36, "streaks")]
    if top is not None:
        o.append(f'<text x="{W - 24}" y="36" text-anchor="end" class="h">busiest on {names[top]}</text>')

    bd, bc = s["best_day"]
    cols = [(f'{s["current"]}', "current", span(*s["cur_span"]), True),
            (f'{s["longest"]}', "longest", span(*s["best_span"]), False),
            (f"{bc}", "best day", short(bd) if bc else "–", False)]
    cw = (W - 48) / 3
    for i, (v, label, sub, hot) in enumerate(cols):
        cx = 24 + cw * i + cw / 2
        style = ' style="fill:url(#g)"' if hot else ""
        unit = "d" if i < 2 else ""
        o.append(f'<g opacity="1">{fade(0.2 + i * 0.12)}'
                 f'<text x="{cx:.1f}" y="92" text-anchor="middle" font-size="32" class="b"{style}>{v}<tspan font-size="15" class="muted" dx="2">{unit}</tspan></text>'
                 f'<text x="{cx:.1f}" y="114" text-anchor="middle" class="cap" font-size="10">{label}</text>'
                 f'<text x="{cx:.1f}" y="131" text-anchor="middle" font-size="11" class="muted">{escape(sub)}</text></g>')

    # weekday bars
    peak = max(wd) or 1
    x0, x1, base, hmax = 24, W - 24, 182, 28
    step = (x1 - x0) / 7
    bw = step - 10
    for i in range(7):
        x = x0 + i * step + 5
        h = max(2.0, wd[i] / peak * hmax)
        fill = "url(#gv)" if i == top else t["faint"]
        o.append(f'<rect x="{x:.1f}" y="{base - h:.1f}" width="{bw:.1f}" height="{h:.1f}" rx="3" fill="{fill}">'
                 f'{grow("height", round(h, 1), 0.5 + i * 0.05)}{grow("y", round(base - h, 1), 0.5 + i * 0.05, start=base)}'
                 f'<title>{names[i]}: {wd[i]}</title></rect>')
        o.append(f'<text x="{x + bw / 2:.1f}" y="{base + 16}" text-anchor="middle" font-size="10" class="mono muted">{days[i]}</text>')
    return svg(W, H, t, "\n".join(o), f"current streak {s['current']} days, longest {s['longest']} days")


def card_langs(s: dict, t: dict) -> str:
    W, H = 413, 210
    o = [heading(24, 36, "languages"),
         f'<text x="{W - 24}" y="36" text-anchor="end" class="h">recent work first</text>']
    x0, x1, y = 24, W - 24, 58
    o.append(f'<clipPath id="bar"><rect x="{x0}" y="{y}" width="{x1 - x0}" height="10" rx="5"/></clipPath>')
    o.append(f'<rect x="{x0}" y="{y}" width="{x1 - x0}" height="10" rx="5" fill="{t["faint"]}"/>')
    o.append('<g clip-path="url(#bar)">')
    x = x0
    for i, (name, p, color) in enumerate(s["langs"]):
        w = p * (x1 - x0)
        o.append(f'<rect x="{x:.2f}" y="{y}" width="{w + 0.5:.2f}" height="10" fill="{color}" opacity="1">{fade(0.15 + i * 0.07, 0.3)}</rect>')
        x += w
    o.append("</g>")

    col_w = (x1 - x0 - 24) / 2
    for i, (name, p, color) in enumerate(s["langs"]):
        col, row = divmod(i, 4)
        lx = x0 + col * (col_w + 24)
        ly = 100 + row * 26
        pct = f"{p * 100:.1f}%" if p < 0.1 else f"{p * 100:.0f}%"
        o.append(f'<g opacity="1">{fade(0.3 + i * 0.06)}'
                 f'<circle cx="{lx + 5}" cy="{ly - 4}" r="5" fill="{color}"/>'
                 f'<text x="{lx + 18}" y="{ly}" font-size="13">{escape(name)}</text>'
                 f'<text x="{lx + col_w}" y="{ly}" text-anchor="end" font-size="12" class="mono muted">{pct}</text></g>')
    return svg(W, H, t, "\n".join(o), "Most used languages: " + ", ".join(n for n, _, _ in s["langs"][:5]))


OCT_REPO = "M2 2.5A2.5 2.5 0 0 1 4.5 0h8.75a.75.75 0 0 1 .75.75v12.5a.75.75 0 0 1-.75.75h-2.5a.75.75 0 0 1 0-1.5h1.75v-2h-8a1 1 0 0 0-.714 1.7.75.75 0 1 1-1.072 1.05A2.495 2.495 0 0 1 2 11.5Zm10.5-1h-8a1 1 0 0 0-1 1v6.708A2.486 2.486 0 0 1 4.5 9h8ZM5 12.25a.25.25 0 0 1 .25-.25h3.5a.25.25 0 0 1 .25.25v3.25a.25.25 0 0 1-.4.2l-1.45-1.087a.249.249 0 0 0-.3 0L5.4 15.7a.25.25 0 0 1-.4-.2Z"
OCT_STAR = "M8 .25a.75.75 0 0 1 .673.418l1.882 3.815 4.21.612a.75.75 0 0 1 .416 1.279l-3.046 2.97.719 4.192a.751.751 0 0 1-1.088.791L8 12.347l-3.766 1.98a.75.75 0 0 1-1.088-.79l.72-4.194L.818 6.374a.75.75 0 0 1 .416-1.28l4.21-.611L7.327.668A.75.75 0 0 1 8 .25Zm0 2.445L6.615 5.5a.75.75 0 0 1-.564.41l-3.097.45 2.24 2.184a.75.75 0 0 1 .216.664l-.528 3.084 2.769-1.456a.75.75 0 0 1 .698 0l2.77 1.456-.53-3.084a.75.75 0 0 1 .216-.664l2.24-2.183-3.096-.45a.75.75 0 0 1-.564-.41L8 2.694Z"
OCT_FORK = "M5 5.372v.878c0 .414.336.75.75.75h4.5a.75.75 0 0 0 .75-.75v-.878a2.25 2.25 0 1 1 1.5 0v.878a2.25 2.25 0 0 1-2.25 2.25h-1.5v2.128a2.251 2.251 0 1 1-1.5 0V8.5h-1.5A2.25 2.25 0 0 1 3.5 6.25v-.878a2.25 2.25 0 1 1 1.5 0ZM5 3.25a.75.75 0 1 0-1.5 0 .75.75 0 0 0 1.5 0Zm6.75.75a.75.75 0 1 0 0-1.5.75.75 0 0 0 0 1.5Zm-3 8.75a.75.75 0 1 0-1.5 0 .75.75 0 0 0 1.5 0Z"


def wrap(text: str, width: int, lines: int) -> list[str]:
    out, cur = [], ""
    for word in text.split():
        if len(cur) + len(word) + (1 if cur else 0) > width:
            out.append(cur)
            cur = word
            if len(out) == lines:
                break
        else:
            cur = f"{cur} {word}" if cur else word
    else:
        out.append(cur)
        return [l for l in out if l]
    out[-1] = out[-1].rstrip(".,;: ") + "…"
    return out


def card_repo(r: dict, t: dict) -> str:
    W, H = 413, 140
    owner, name = r["name"].split("/")
    label = name if owner.lower() == LOGIN.lower() else r["name"]
    o = [f'<path d="{OCT_REPO}" transform="translate(24 22)" fill="{t["muted"]}"/>',
         f'<text x="48" y="35" font-size="15" class="b" style="fill:{t["a1"]}">{escape(label)}</text>']
    if r.get("tag"):
        tw = len(r["tag"]) * 6.6 + 18
        o.append(f'<rect x="{W - 24 - tw:.0f}" y="21" width="{tw:.0f}" height="20" rx="10" fill="none" stroke="{t["border"]}"/>'
                 f'<text x="{W - 24 - tw / 2:.0f}" y="35" text-anchor="middle" font-size="11" class="muted">{escape(r["tag"])}</text>')
    for i, line in enumerate(wrap(r["description"] or "No description yet.", 56, 2)):
        o.append(f'<text x="24" y="{66 + i * 19}" font-size="13" class="muted">{escape(line)}</text>')
    x = 24
    if r.get("lang"):
        o.append(f'<circle cx="{x + 6}" cy="117" r="6" fill="{r["lang_color"] or t["muted"]}"/>'
                 f'<text x="{x + 18}" y="121" font-size="12" class="muted">{escape(r["lang"])}</text>')
        x += 18 + len(r["lang"]) * 7.2 + 18
    o.append(f'<path d="{OCT_STAR}" transform="translate({x:.0f} 109)" fill="{t["muted"]}"/>'
             f'<text x="{x + 21:.0f}" y="121" font-size="12" class="muted">{fmt(r["stars"])}</text>')
    x += 21 + len(fmt(r["stars"])) * 7.2 + 18
    o.append(f'<path d="{OCT_FORK}" transform="translate({x:.0f} 109)" fill="{t["muted"]}"/>'
             f'<text x="{x + 21:.0f}" y="121" font-size="12" class="muted">{fmt(r["forks"])}</text>')
    return svg(W, H, t, "\n".join(o), f"{r['name']}: {r['description']}")


def slug(name: str) -> str:
    return name.split("/")[1].lower()


# ── main ───────────────────────────────────────────────────────────────────────

def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--fixture", help="render from a saved JSON instead of the API")
    ap.add_argument("--dump", help="save fetched data to this JSON file")
    args = ap.parse_args()

    if args.fixture:
        data = json.loads(Path(args.fixture).read_text())
    else:
        token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
        if not token:
            raise SystemExit("set GH_TOKEN (or use --fixture)")
        data = fetch(token)
        if args.dump:
            Path(args.dump).write_text(json.dumps(data, indent=1))

    s = derive(data)
    s["commits"] = data["commits_year"]
    OUT.mkdir(exist_ok=True)
    for theme, t in THEMES.items():
        files = {
            f"hero-{theme}.svg": card_hero(s, data, t),
            f"overview-{theme}.svg": card_overview(s, data, t),
            f"streak-{theme}.svg": card_streak(s, t),
            f"languages-{theme}.svg": card_langs(s, t),
            **{f"repo-{slug(r['name'])}-{theme}.svg": card_repo(r, t) for r in data["featured"]},
        }
        for name, content in files.items():
            (OUT / name).write_text(content, encoding="utf-8")
    print(f"wrote cards to {OUT}: {s['year_total']} contributions/12mo, streak {s['current']}, "
          f"langs {[n for n, _, _ in s['langs']]}")


if __name__ == "__main__":
    main()
