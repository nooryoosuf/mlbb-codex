"""Fetch live ranked hero rates (win / pick / ban) for the meta board.

Source: MLBBDex's hero statistics pages, which republish the official Mobile
Legends ranked statistics (all ranks, rolling 7 days) together with tier
letters. The site asks to be credited and linked; we keep its attribution in
the dataset and surface it in the UI.

Usage:
    python scripts/fetch_meta.py [--refresh]

Output: src/data/meta.json (heroes matched to our slugs).
"""
import html
import json
import os
import re
import sys
import time

import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE = os.path.join(ROOT, "scripts", ".cache", "meta.json")
OUT = os.path.join(ROOT, "src", "data", "meta.json")
BASE = "https://mlbbdex.com/en/statistics"
UA = {"User-Agent": "mlbb-codex/1.0 (+https://github.com/nooryoosuf/mlbb-codex)"}
LANE_NAMES = {
    "exp lane": "Exp Lane",
    "gold lane": "Gold Lane",
    "mid lane": "Mid Lane",
    "jungle": "Jungle",
    "roam": "Roam",
}


def normalize_lane(value: str) -> str:
    parts = []
    for lane in value.split(","):
        lane = lane.strip()
        if not lane:
            continue
        canonical = LANE_NAMES.get(lane.lower(), lane)
        if canonical not in parts:
            parts.append(canonical)
    return " / ".join(parts)


def parse_page(text: str) -> dict:
    snapshot_match = re.search(r'<time[^>]*datetime="(\d{4}-\d{2}-\d{2})', text, flags=re.I)
    patch_match = re.search(r"Patch\s+(\d+\.\d+\.\d+[a-z]?)", text)
    total_match = re.search(r"to \d+ of (\d+)", text)

    heroes = []
    for row in re.findall(r'<tr role="row">(.*?)</tr>', text, flags=re.S):
        slug_match = re.search(r'href="/en/heroes/([^"]+)"', row)
        name_match = re.search(r"<b>([^<]+)", row)
        meta_match = re.search(r"<small>.*?<span>([^<]+)</span></small>", row, flags=re.S)
        tier_match = re.search(r'data-tier="([^"]+)"[^>]*class="crest', row)

        def rate(column: str):
            match = re.search(rf'data-column="{column}"[^>]*>([\d.]+)%', row)
            return float(match.group(1)) if match else None

        if not (slug_match and name_match):
            continue

        name = html.unescape(name_match.group(1)).rstrip("*").strip()
        meta = html.unescape(meta_match.group(1)).strip() if meta_match else ""
        lane_text = meta.split("·")[-1] if "·" in meta else ""

        heroes.append(
            {
                "slug": slug_match.group(1),
                "name": name,
                "lane": normalize_lane(lane_text),
                "tier": tier_match.group(1) if tier_match else None,
                "winRate": rate("win"),
                "pickRate": rate("pick"),
                "banRate": rate("ban"),
            }
        )

    return {
        "snapshot": snapshot_match.group(1) if snapshot_match else None,
        "patch": patch_match.group(1) if patch_match else None,
        "total": int(total_match.group(1)) if total_match else None,
        "heroes": heroes,
    }


def fetch_all() -> dict:
    response = requests.get(BASE, headers=UA, timeout=60)
    response.raise_for_status()
    first = parse_page(response.text)
    heroes = list(first["heroes"])

    total = first["total"] or len(heroes)
    page = 2
    while len(heroes) < total and page <= 20:
        url = f"{BASE}/page/{page}"
        response = requests.get(url, headers=UA, timeout=60)
        response.raise_for_status()
        parsed = parse_page(response.text)
        if not parsed["heroes"]:
            break
        heroes.extend(parsed["heroes"])
        print(f"  page {page}: {len(parsed['heroes'])} heroes", flush=True)
        page += 1
        time.sleep(0.3)

    return {
        "snapshot": first["snapshot"],
        "patch": first["patch"],
        "heroes": heroes,
    }


def main() -> None:
    if os.path.exists(CACHE) and "--refresh" not in sys.argv:
        payload = json.load(open(CACHE, encoding="utf-8"))
        print(f"cache: {len(payload.get('heroes', []))} heroes")
    else:
        payload = fetch_all()
        os.makedirs(os.path.dirname(CACHE), exist_ok=True)
        json.dump(payload, open(CACHE, "w", encoding="utf-8"), ensure_ascii=False, indent=0)
        print(f"fetched {len(payload.get('heroes', []))} heroes")

    source_heroes = json.load(open(os.path.join(ROOT, "src", "data", "heroes.json"), encoding="utf-8"))
    known = {hero["slug"]: hero for hero in source_heroes}

    rows = []
    unmatched = []
    for entry in payload.get("heroes", []):
        hero = known.get(entry.get("slug"))
        if not hero:
            unmatched.append(entry.get("name", entry.get("slug")))
            continue
        rows.append(
            {
                "slug": hero["slug"],
                "name": hero["name"],
                "lane": entry.get("lane") or (hero.get("lanes") or [""])[0],
                "tier": entry.get("tier"),
                "winRate": entry.get("winRate"),
                "pickRate": entry.get("pickRate"),
                "banRate": entry.get("banRate"),
            }
        )

    rows.sort(key=lambda row: (-(row["winRate"] or 0), row["name"]))
    matched_slugs = {row["slug"] for row in rows}
    missing = sorted(hero["name"] for hero in source_heroes if hero["slug"] not in matched_slugs)

    patch = payload.get("patch")
    snapshot = payload.get("snapshot")
    out = {
        "snapshot": snapshot,
        "patch": patch,
        "source": (
            "MLBBDex hero statistics — all ranks, rolling 7 days"
            + (f", patch {patch}" if patch else "")
        ),
        "attribution": (
            "Data: MLBBDex tier list and statistics, derived from official Mobile Legends ranked "
            "data. MLBBDex is an independent fan site, not affiliated with Moonton. Cite the page "
            "URL — numbers change as the meta moves."
        ),
        "url": "https://mlbbdex.com/en/statistics",
        "heroes": rows,
    }
    json.dump(out, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=0)
    print(f"snapshot={snapshot} patch={patch} matched={len(rows)} unmatched={unmatched} no_rate={missing}")
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
