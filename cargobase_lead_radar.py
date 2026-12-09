#!/usr/bin/env python3
"""Cargobase Lead Radar.

Finds manufacturers that are about to buy a lot of spot (unplanned) freight:
new plants starting up, new lines ramping, and plants about to open.
Scores every lead out of 100 and writes radar.json, radar.csv and index.html.

Standard library only. Runs locally or in Google Colab.

    python cargobase_lead_radar.py              # live news scan + seed leads
    python cargobase_lead_radar.py --no-live    # score the seed leads only
"""
import argparse
import csv
import datetime as dt
import html
import json
import os
import re
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

HERE = os.path.dirname(os.path.abspath(__file__))

# ---------------------------------------------------------------- scoring

TRIGGER_POINTS = {        # how strongly the event creates spot-buy freight
    "startup": 30,        # plant opened / production started
    "opening_soon": 26,   # opens or starts mass production within ~6 months
    "ramp": 24,           # new line, capacity ramp, headcount ramp
    "construction": 12,   # being built, start more than 6 months out
    "announced": 8,       # investment announced only
}
TRIGGER_LABEL = {
    "startup": "Plant start-up",
    "opening_soon": "Opening soon",
    "ramp": "Ramp / new line",
    "construction": "Under construction",
    "announced": "Announced",
}
INDUSTRY_POINTS = {       # Cargobase's core verticals score highest
    "Automotive": 20, "Semiconductor": 20,
    "Electronics": 14, "Aerospace": 14, "Industrial machinery": 14,
    "Oil & gas": 12, "Other": 6,
}
SCALE_POINTS = {"multinational": 15, "regional": 9, "single": 4}

REGION = {  # country -> (region, office points)
    "Mexico": ("Americas", 10), "United States": ("Americas", 10), "Canada": ("Americas", 8),
    "Malaysia": ("Asia", 10), "Singapore": ("Asia", 10), "Thailand": ("Asia", 8),
    "Vietnam": ("Asia", 8), "Indonesia": ("Asia", 7), "India": ("Asia", 7),
    "Philippines": ("Asia", 7), "China": ("Asia", 6), "Japan": ("Asia", 6),
    "Netherlands": ("Europe", 10), "Germany": ("Europe", 10), "Belgium": ("Europe", 10),
    "Poland": ("Europe", 9), "Czech Republic": ("Europe", 9), "Slovakia": ("Europe", 9),
    "Hungary": ("Europe", 9), "Romania": ("Europe", 8), "Spain": ("Europe", 8),
    "France": ("Europe", 9), "Italy": ("Europe", 8), "Sweden": ("Europe", 8),
    "United Kingdom": ("Europe", 8), "Austria": ("Europe", 9), "Portugal": ("Europe", 7),
    "Morocco": ("Europe", 6),
}

PERSONA = {
    "Automotive": "Plant Logistics Manager / Head of Inbound Logistics",
    "Semiconductor": "Head of Logistics / Supply Chain, local entity",
    "Electronics": "Regional Logistics Director",
    "Aerospace": "Site Supply Chain Manager",
    "Industrial machinery": "Operations / Purchasing lead",
    "Oil & gas": "Logistics & Materials Manager",
    "Other": "Head of Logistics",
}


def timing_points(event_date, today, trigger=None):
    """Spot-buy demand peaks in the months around start-up, then settles into contracts."""
    if trigger in ("construction", "announced"):
        return 8                       # start-up is far off whatever the news date
    if not event_date:
        return 6
    days = (today - dt.date.fromisoformat(event_date)).days   # positive = in the past
    if 0 <= days <= 90:
        return 20
    if -120 <= days < 0:
        return 18
    if 90 < days <= 180:
        return 15
    if -240 <= days < -120:
        return 12
    if 180 < days <= 365:
        return 8
    return 3


def score(lead, today):
    country = lead.get("country", "")
    region, office = REGION.get(country, ("Other", 5))
    parts = {
        "Trigger": TRIGGER_POINTS.get(lead.get("trigger_type"), 8),
        "Timing": timing_points(lead.get("event_date"), today, lead.get("trigger_type")),
        "Industry fit": INDUSTRY_POINTS.get(lead.get("industry"), 6),
        "Scale": SCALE_POINTS.get(lead.get("scale"), 9),
        "Office reach": office,
        "Contact": 5 if lead.get("contact_name") else 3,   # named person beats a role
    }
    total = sum(parts.values())
    tier = "A" if total >= 90 else "B" if total >= 75 else "C"
    # Gate: leads found automatically can't be tier A until a person checks the proof.
    if not lead.get("verified") and tier == "A":
        tier = "B"
    lead.update(region=region, score=total, tier=tier, breakdown=parts,
                trigger_label=TRIGGER_LABEL.get(lead.get("trigger_type"), "Signal"))
    lead.setdefault("who", PERSONA.get(lead.get("industry"), PERSONA["Other"]))
    lead["opener"] = opener(lead)
    return lead


def opener(lead):
    co, where = lead["company"], lead.get("country") or "new"
    where = "the " + where if where.startswith("United") else where
    first = {
        "startup": f"Saw that {co} has opened its new site in {where}.",
        "opening_soon": f"Saw that {co}'s new plant in {where} starts production soon.",
        "ramp": f"Saw that {co} is ramping up its plant in {where}.",
    }.get(lead.get("trigger_type"), f"Saw that {co} is building a new plant in {where}.")
    if lead.get("trigger_type") in ("construction", "announced"):
        rest = ("How a new site books urgent freight usually gets decided before start-up, and it "
                "often ends up as email and spreadsheets. Worth 15 minutes to compare how other "
                "manufacturers set up spot-buy freight for a new plant?")
    else:
        rest = ("The first months of a new site are when most urgent freight falls outside contracted "
                "lanes and gets booked by email and spreadsheet. Worth 15 minutes to compare how other "
                "manufacturers handle spot-buy freight during a ramp-up?")
    return f"{first} {rest}"


# ---------------------------------------------------------------- live scan

QUERIES = [  # (query, industry hint)
    ('"new plant" automotive Mexico', "Automotive"),
    ('"starts production" automotive plant Europe', "Automotive"),
    ('"opens" automotive supplier plant Poland OR Hungary OR Czech', "Automotive"),
    ('semiconductor plant opens Malaysia OR Penang OR Kulim', "Semiconductor"),
    ('semiconductor facility opens Thailand OR Vietnam OR Singapore', "Semiconductor"),
    ('semiconductor plant "begins production" United States', "Semiconductor"),
    ('electronics manufacturing plant opens Vietnam OR Thailand OR India', "Electronics"),
    ('aerospace plant opens "production" Mexico OR Europe', "Aerospace"),
    ('industrial machinery new factory opens 2026', "Industrial machinery"),
    ('nearshoring plant "Nuevo Leon" OR Monterrey opens', "Other"),
]

TRIGGER_WORDS = [
    ("opening_soon", r"\b(will (begin|start) (production|operations)|set to open|due to (open|start)|scheduled to (open|begin|start))\b"),
    ("startup", r"\b(opens|opened|inaugurat\w+|starts production|begins production|begins operations|mass production|commences)\b"),
    ("ramp", r"\b(expands|expansion|new line|ramp(s|ing)? up|adds capacity)\b"),
    ("construction", r"\b(breaks ground|groundbreaking|construction|to build)\b"),
    ("announced", r"\b(invest(s|ment)?|plans|announces)\b"),
]
INDUSTRY_WORDS = [
    ("Semiconductor", r"semiconductor|chip|wafer|fab\b|osat|packaging and test"),
    ("Automotive", r"automotive|auto parts|vehicle|truck|ev\b|battery|car maker|carmaker"),
    ("Aerospace", r"aerospace|aircraft|aviation|defen[cs]e"),
    ("Electronics", r"electronics|pcb|connector|server|display"),
    ("Industrial machinery", r"machinery|automation|equipment|industrial"),
    ("Oil & gas", r"oil|gas|lng|refinery"),
]
VERB = re.compile(r"\s(opens|opened|inaugurates|starts|begins|breaks ground|invests|to build|expands|plans|announces|completes)\b", re.I)


def fetch(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (lead-radar)"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def classify(text, table, default):
    for name, pat in table:
        if re.search(pat, text, re.I):
            return name
    return default


def find_country(text):
    for c in sorted(REGION, key=len, reverse=True):
        if c.lower() in text.lower():
            return c
    for city, c in [("Monterrey", "Mexico"), ("Nuevo Leon", "Mexico"), ("Penang", "Malaysia"),
                    ("Kulim", "Malaysia"), ("Johor", "Malaysia"), ("Texas", "United States"),
                    ("Arizona", "United States"), ("Bangkok", "Thailand")]:
        if city.lower() in text.lower():
            return c
    return ""


def scan_live(days, today, limit=None):
    leads, seen = [], set()
    for q, hint in QUERIES[:limit]:
        url = "https://news.google.com/rss/search?" + urllib.parse.urlencode(
            {"q": f"{q} when:{days}d", "hl": "en-US", "gl": "US", "ceid": "US:en"})
        try:
            root = ET.fromstring(fetch(url))
        except Exception as e:  # network blocked, rate-limited, etc.
            print(f"  ! skipped query ({e.__class__.__name__}): {q}", file=sys.stderr)
            continue
        for item in root.iter("item"):
            title = html.unescape(item.findtext("title") or "")
            link = item.findtext("link") or ""
            try:
                pub = dt.datetime.strptime(item.findtext("pubDate")[:16], "%a, %d %b %Y").date()
            except Exception:
                pub = today
            headline = title.rsplit(" - ", 1)[0]
            m = VERB.search(headline)
            if not m:
                continue
            company = headline[:m.start()].strip(" '\"")
            if not (2 <= len(company) <= 40) or company.lower() in seen:
                continue
            country = find_country(headline)
            if not country:
                continue
            seen.add(company.lower())
            leads.append({
                "company": company, "site": "", "country": country,
                "industry": classify(headline, INDUSTRY_WORDS, hint),
                "trigger_type": classify(headline, TRIGGER_WORDS, "announced"),
                "event_date": pub.isoformat(), "date_note": f"News dated {pub.isoformat()}",
                "scale": "regional", "summary": headline, "why_spot": "",
                "proof_url": link, "verified": False, "source": "auto",
            })
    return leads


def merge(seed, live):
    names = {s["company"].lower() for s in seed}
    return seed + [l for l in live if not any(n in l["company"].lower() or l["company"].lower() in n for n in names)]


# ---------------------------------------------------------------- outputs

def write_outputs(leads, out_dir, today):
    leads.sort(key=lambda x: (-x["score"], x["company"]))
    meta = {"generated": today.isoformat(), "count": len(leads),
            "tiers": {t: sum(1 for l in leads if l["tier"] == t) for t in "ABC"}}
    data = {"meta": meta, "leads": leads}
    with open(os.path.join(out_dir, "radar.json"), "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    cols = ["tier", "score", "company", "site", "country", "region", "industry", "trigger_label",
            "event_date", "date_note", "who", "why_spot", "opener", "proof_url", "verified"]
    with open(os.path.join(out_dir, "radar.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(leads)
    tpl = os.path.join(HERE, "template.html")
    if os.path.exists(tpl):
        page = open(tpl, encoding="utf-8").read().replace(
            "/*__DATA__*/null", json.dumps(data, ensure_ascii=False).replace("</", "<\\/"))
        with open(os.path.join(out_dir, "index.html"), "w", encoding="utf-8") as f:
            f.write(page)
    return meta


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--no-live", action="store_true", help="skip the news scan")
    ap.add_argument("--days", type=int, default=60, help="news window in days")
    ap.add_argument("--seed", default=os.path.join(HERE, "seed_leads.json"))
    ap.add_argument("--out", default=HERE)
    ap.add_argument("--today", default=None, help="score as of YYYY-MM-DD")
    a = ap.parse_args(argv)
    today = dt.date.fromisoformat(a.today) if a.today else dt.date.today()

    seed = json.load(open(a.seed, encoding="utf-8"))
    live = [] if a.no_live else scan_live(a.days, today)
    print(f"  seed {len(seed)} | live {len(live)}")
    leads = [score(l, today) for l in merge(seed, live)]
    meta = write_outputs(leads, a.out, today)
    print(f"  {meta['count']} leads: A {meta['tiers']['A']}, B {meta['tiers']['B']}, C {meta['tiers']['C']}")


if __name__ == "__main__":
    main()
