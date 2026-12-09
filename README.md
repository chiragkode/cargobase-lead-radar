# Cargobase Lead Radar

An independent demo by Chirag Kode. It is not a Cargobase tool, it uses public sources only, and no company listed has been contacted.

## What it does, in one line

It finds manufacturers whose new plants are starting up or ramping right now, because that is when a plant books the most spot-buy freight, and tells an SDR who to call, why now and what to say first.

## The idea

A new plant runs on urgent shipments for its first months: tooling, spares, first lots, missing parts. Contracted lanes aren't set up yet, so most of it gets booked by email and spreadsheet. That is the exact problem Cargobase solves, and the start-up date is public. So the radar watches for plant openings, start-ups, new lines and groundbreakings in Cargobase's industries (automotive, semiconductor, electronics, aerospace, machinery) and regions (Americas, Asia, Europe).

## How it works

1. **Collect.** Scans Google News by industry and region for plant openings, production starts, new lines and groundbreakings.
2. **Read.** Pulls the company, country, industry and trigger type from each headline. Drops companies already on the list.
3. **Score out of 100.** Every point can be checked:

| Part | Points | Rule |
|---|---|---|
| Trigger | 8–30 | Start-up 30, opening soon 26, ramp or new line 24, construction 12, announced 8 |
| Timing | 3–20 | 20 within 3 months after start-up, 18 within 4 months before, falling after |
| Industry fit | 6–20 | Automotive, semiconductor 20; electronics, aerospace, machinery 14 |
| Scale | 4–15 | Multinational 15, regional 9, single site 4 |
| Office reach | 5–10 | Near Cargobase offices (Monterrey, KL, Singapore, Amsterdam, US) |
| Contact | 3–5 | Named person 5, role only 3 |

Tier A is 90+, tier B 75–89, tier C below 75. **Gate:** leads found automatically can't reach tier A until a person checks the proof link.

4. **Route.** Each lead gets who to call, why spot-buy freight spikes there now, an opening line and a proof link.

## Current read (9 Dec 2026)

- 20 hand-checked leads: 9 tier A, 8 tier B, 3 tier C
- 7 plants are inside the spot-buy window today (4 months before start-up to 3 months after)
- Best timing: Desay SV (Spain) and Zhongding (Mexico) are open but haven't started mass production, so their freight process is being set up now

## Run it

```bash
python cargobase_lead_radar.py              # live news scan + seed leads
python cargobase_lead_radar.py --no-live    # score the seed leads only
python cargobase_lead_radar.py --days 30    # shorter news window
```

Python 3.9+, standard library only, runs in Google Colab.

## Files

| File | What it is |
|---|---|
| `cargobase_lead_radar.py` | The scanner and scoring engine |
| `seed_leads.json` | 20 leads checked by hand against public sources |
| `template.html` | Page template; the script fills it to make `index.html` |
| `index.html` | The live page |
| `radar.json` / `radar.csv` | Output. The CSV imports into HubSpot |

## Limits

- It finds plants, not people. An SDR still names one person per account in Sales Navigator or ZoomInfo.
- Headline parsing is rough. Auto-found leads are candidates until someone checks the proof.
- Some dates come from stated windows ("autumn 2026", "Q1 2027") and are marked approximate.
- Weights are a starting guess. After the first 50 calls, they should be reset from which triggers actually booked meetings.
