# CFP Tracker

A single-page, dependency-free view of open calls and deadlines for music technology, creative AI, digital art and HCI venues — generated from a maintained ledger.

**Live page:** see the repository's GitHub Pages URL.

## What it does

- One card per venue: edition dates, what's being solicited, status (`open` / `closed` / `unknown`), and every dated deadline as its own chip.
- Countdowns (`3d`, `22d`, `153d`) are computed **in the browser**, so they stay correct between rebuilds — no cron-driven redraw needed for time to pass.
- Chips turn red at ≤14 days, amber at ≤30 days; past deadlines dim out.
- Search across venue, track, city and topic; filters for open calls, closing within 30 days, and unknown-status venues.
- Sort order is "next deadline first", with closed/undated venues pushed to the bottom.
- `events.ics` is a calendar feed of every dated deadline; `data.json` is the same data in machine-readable form.

## Files

| Path | Purpose |
| --- | --- |
| `deadlines.md` | The ledger — the only file you edit by hand. |
| `build_site.py` | Parser + generator. Reads `deadlines.md`, writes `index.html`, `data.json`, `events.ics`. |
| `index.html` | Generated page (self-contained: inline CSS + JS, no CDN, no build step). |
| `data.json` | Generated data model. |
| `events.ics` | Generated calendar feed. |
| `.github/workflows/build.yml` | Rebuilds the generated files whenever `deadlines.md` or the builder changes. |

## Ledger format

```
- Venue | Edition/event dates | What | Deadline(s) | Status | URL
```

- Status is `open`, `closed` or `unknown`; anything after the status word is kept as a note.
- The deadline field is free text, one `;`-separated group per track. Every date inside it becomes a chip; the text before the date becomes the chip label. So `abstract 9 Mar 2027; full paper 16 Mar 2027` gives two chips, and `papers due 10 Sept 2026 (passed), resubmission 3 Dec 2026` gives two chips from one group.
- Dates inside parentheses that say `verified`, `announced`, `published`, `per site` or `all marked tentative` are treated as provenance notes, not deadlines.
- Undated text is preserved as a dashed chip rather than dropped.

## Rebuild locally

```bash
python3 build_site.py      # no dependencies beyond the stdlib
```

Then open `index.html`.

## Deploy

GitHub Pages serves `index.html` from the repository root on `main`. The workflow keeps the generated files in sync with the ledger.
