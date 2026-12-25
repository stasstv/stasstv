#!/usr/bin/env python3
"""Generate a small, deterministic SVG using only public GitHub REST API data.
No PAT, no account credentials, no private contribution access.
Failure leaves the previous image untouched.
"""
from collections import Counter
from datetime import datetime, timezone
from html import escape
from pathlib import Path
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen
import json
import xml.etree.ElementTree as ET

LOGIN = "stasstv"
OUTPUT = Path(__file__).resolve().parents[1] / "github-metrics.svg"
API = "https://api.github.com"
HEADERS = {
    "Accept": "application/vnd.github+json",
    "User-Agent": "stasstv-public-profile-metrics",
    "X-GitHub-Api-Version": "2022-11-28",
}


def get(path):
    if not path.startswith("/"):
        raise ValueError("Expected relative GitHub API path")
    with urlopen(Request(API + path, headers=HEADERS), timeout=20) as response:
        return json.load(response)


def pages(path):
    separator = "&" if "?" in path else "?"
    result = []
    for page in range(1, 21):
        data = get(f"{path}{separator}per_page=100&page={page}")
        if not isinstance(data, list):
            raise ValueError("Unexpected pagination response")
        result.extend(data)
        if len(data) < 100:
            return result
    raise RuntimeError("Pagination limit reached; refusing partial statistics")


def collect():
    user = get(f"/users/{LOGIN}")
    if user.get("login", "").lower() != LOGIN:
        raise ValueError("Unexpected user")
    repos = [r for r in pages(f"/users/{LOGIN}/repos?type=owner")
             if r.get("private") is False and r.get("owner", {}).get("login", "").lower() == LOGIN]
    starred = {r["id"] for r in pages(f"/users/{LOGIN}/starred")
               if r.get("private") is False}
    languages = Counter()
    today = datetime.now(timezone.utc)
    last = today.year * 12 + today.month - 1
    months = [f"{i // 12:04d}-{i % 12 + 1:02d}" for i in range(last - 5, last + 1)]
    monthly_commits = dict.fromkeys(months, 0)
    since = months[0] + "-01T00:00:00Z"
    for repo in repos:
        if repo.get("fork") or repo["name"].lower() == LOGIN:
            continue
        data = get(f"/repos/{LOGIN}/{quote(repo['name'], safe='')}/languages")
        if not isinstance(data, dict) or any(type(v) is not int or v < 0 for v in data.values()):
            raise ValueError("Unexpected languages response")
        languages.update(data)
        if not data and not repo.get("size"):
            continue
        query = urlencode({"author": LOGIN, "sha": repo["default_branch"], "since": since})
        commits = pages(f"/repos/{LOGIN}/{quote(repo['name'], safe='')}/commits?{query}")
        seen = set()
        for commit in commits:
            sha = commit["sha"]
            month = commit["commit"]["author"]["date"][:7]
            if sha not in seen and month in monthly_commits:
                monthly_commits[month] += 1
            seen.add(sha)
    year = datetime.fromisoformat(user["created_at"].replace("Z", "+00:00")).year
    return {
        "repos": len(repos),
        "starred": len(starred),
        "followers": int(user["followers"]),
        "year": year,
        "languages": languages,
        "monthly_commits": monthly_commits,
    }


def render(stats):
    width, height = 760, 432
    labels = [("Public repositories", stats["repos"]),
              ("Public starred repos", stats["starred"]),
              ("Followers", stats["followers"]),
              ("Member since", stats["year"])]
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" role="img" aria-labelledby="title description">',
        '<title id="title">Public GitHub metrics for stasstv</title>',
        '<desc id="description">' + escape(", ".join(f"{label}: {value}" for label, value in labels)) + '</desc>',
        '<rect x="0.5" y="0.5" width="759" height="431" rx="14" fill="#0d1726" stroke="#30455b"/>',
        '<text x="24" y="35" fill="#8fbbdf" font-family="monospace" font-size="12" font-weight="700" letter-spacing="2">GITHUB / PUBLIC METRICS</text>',
        '<text x="24" y="65" fill="#f3f6fa" font-family="system-ui, sans-serif" font-size="23" font-weight="700">stasstv · Account overview</text>',
        '<path d="M24 80H736" stroke="#30455b"/>',
    ]
    boxw, gap = 169, 12
    for i, (label, value) in enumerate(labels):
        x = 24 + i * (boxw + gap)
        parts += [
            f'<rect x="{x}" y="96" width="{boxw}" height="77" rx="9" fill="#18283b" stroke="#30455b"/>',
            f'<text x="{x+12}" y="118" fill="#b9c9dc" font-family="system-ui, sans-serif" font-size="12">{escape(label)}</text>',
            f'<text x="{x+12}" y="151" fill="#e7f2ff" font-family="system-ui, sans-serif" font-size="27" font-weight="700">{str(value) if label=="Member since" else format(value,",d")}</text>',
        ]
    parts.append('<text x="24" y="202" fill="#e7f2ff" font-family="system-ui, sans-serif" font-size="15" font-weight="650">Public code languages</text>')
    parts.append('<text x="736" y="202" text-anchor="end" fill="#a5b7cd" font-family="system-ui, sans-serif" font-size="11">by bytes · excluding profile and forks</text>')
    langs = stats["languages"]
    total = sum(langs.values())
    colors = ["#62a7df", "#e7ba6a", "#69c69d", "#c5a1f2", "#e79191"]
    if total:
        ordered = sorted(((k, v) for k, v in langs.items() if v), key=lambda kv: (-kv[1], kv[0]))
        top = ordered[:4]
        rest = total - sum(v for _, v in top)
        if rest:
            top.append(("Other", rest))
        parts.append('<rect x="24" y="215" width="712" height="10" rx="5" fill="#30455b"/>')
        x = 24.0
        for i, (name, value) in enumerate(top):
            w = value * 712 / total
            parts.append(f'<rect x="{x:.2f}" y="215" width="{w:.2f}" height="10" fill="{colors[i]}"/>')
            x += w
        for i, (name, value) in enumerate(top):
            col, row = i % 3, i // 3
            x, y = 24 + col * 239, 247 + row * 20
            short = name if len(name) <= 23 else name[:22] + "…"
            label = f"{short}  {value / total:.1%}"
            parts += [
                f'<circle cx="{x+4}" cy="{y-4}" r="4" fill="{colors[i]}"/>',
                f'<text x="{x+14}" y="{y}" fill="#d0ddee" font-family="system-ui, sans-serif" font-size="12">{escape(label)}</text>',
            ]
    else:
        parts.append('<text x="24" y="235" fill="#a5b7cd" font-family="system-ui, sans-serif" font-size="13">No language data in eligible public repositories.</text>')
    monthly = stats["monthly_commits"]
    maximum = max(1, max(monthly.values()))
    parts.append('<path d="M24 278H736" stroke="#30455b"/>')
    parts.append('<text x="24" y="299" fill="#e7f2ff" font-family="system-ui, sans-serif" font-size="15" font-weight="650">Public code commits · last 6 months</text>')
    parts.append('<text x="736" y="299" text-anchor="end" fill="#a5b7cd" font-family="system-ui, sans-serif" font-size="11">own public non-fork repos · default branch · excludes this profile</text>')
    parts.append('<path d="M24 382H736" stroke="#30455b"/>')
    for i, (month, count) in enumerate(monthly.items()):
        x = 56 + i * 117
        bar = 50 * count / maximum
        y = 382 - bar
        if count:
            parts.append(f'<rect x="{x}" y="{y:.2f}" width="78" height="{bar:.2f}" rx="3" fill="#62a7df"/>')
        else:
            parts.append(f'<path d="M{x} 381h78" stroke="#516578" stroke-width="2"/>')
        parts += [
            f'<text x="{x+39}" y="{y-7:.2f}" text-anchor="middle" fill="#d0ddee" font-family="monospace" font-size="12">{count}</text>',
            f'<text x="{x+39}" y="398" text-anchor="middle" fill="#a5b7cd" font-family="monospace" font-size="10">{escape(month)}</text>',
        ]
    parts.append('<path d="M24 410H736" stroke="#30455b"/>')
    parts.append('<text x="24" y="424" fill="#a5b7cd" font-family="system-ui,sans-serif" font-size="10">Source: GitHub public API · no private repositories or private activity</text>')
    parts.append('<text x="736" y="424" text-anchor="end" fill="#8fbbdf" font-family="monospace" font-size="10">PUBLIC DATA ONLY</text>')
    parts.append('</svg>')
    return "\n".join(parts) + "\n"


def main():
    stats = collect()
    image = render(stats)
    ET.fromstring(image)
    temporary = OUTPUT.with_suffix(".svg.tmp")
    temporary.write_text(image, encoding="utf-8")
    temporary.replace(OUTPUT)
    print("Public statistics:", {k: v for k, v in stats.items() if k != "languages"})
    print("Language bytes:", dict(stats["languages"]))


if __name__ == "__main__":
    main()
