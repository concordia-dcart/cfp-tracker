#!/usr/bin/env python3
"""Build a static CFP deadline page from the deadlines.md ledger.

Input : ../deadlines.md   (Venue | Dates | What | Deadlines | Status | URL)
Output: index.html, data.json, events.ics  (in the repo root, next to this dir)

Deadline dates are parsed into ISO strings; the page computes "days left" in the
browser at view time, so the countdown stays correct between rebuilds.
"""
from __future__ import annotations

import json
import re
import sys
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo
from pathlib import Path

HERE = Path(__file__).resolve().parent
LEDGER = HERE / "deadlines.md"
OUT = HERE  # write generated files next to deadlines.md (repo root)

MONTHS = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "sept": 9, "oct": 10, "nov": 11, "dec": 12,
}
MON = r"(?P<mon>Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.?"

# 19 Jan 2027
RE_FULL = re.compile(r"(?P<d>\d{1,2})\s+" + MON + r"\s+(?P<y>\d{4})", re.I)
# 3 Dec 2026 (22:00 UTC) handled by RE_FULL; month-year only: Oct 2026
RE_MONTH = re.compile(r"(?<!\d)" + MON + r"\s+(?P<y>\d{4})", re.I)


def month_num(tok: str) -> int:
    t = tok.lower().rstrip(".")
    return MONTHS.get(t[:4]) or MONTHS.get(t[:3]) or MONTHS[t]

STATUS_WORDS = ("open", "closed", "unknown")


def parse_status(raw: str) -> tuple[str, str]:
    """'open (11 Jan 2027 tracks); research track closed' -> ('open', extra)."""
    low = raw.lower()
    head = "unknown"
    for w in ("open", "closed"):
        if re.match(rf"^\s*{w}\b", low):
            head = w
            break
    else:
        if "closed" in low:
            head = "closed"
        elif "open" in low:
            head = "open"
    return head, raw.strip()


def clean_label(text: str) -> str:
    """Trim a deadline segment down to its human label."""
    t = re.sub(r"\s+", " ", text).strip(" .;,:")
    t = re.sub(r"\b(due|deadline|deadlines|submissions?|submission deadline)\s*$", "", t, flags=re.I)
    t = re.sub(r"\(\s*$", "", t)
    t = re.sub(r"\s*(\(all tentative per site\)|\(all tentative\))\s*$", "", t, flags=re.I)
    t = re.sub(r"\([^()]*$", "", t)          # orphaned "(AoE" left after cutting the date
    t = re.sub(r"^[^()]*\)\s*", "", t)       # orphaned "UTC)" at the start
    t = t.strip(" .;,:()-")
    return t


def enclosing_paren(text: str, pos: int) -> tuple[int, int] | None:
    """Span of the parenthesised group containing `pos`, if any."""
    depth = 0
    open_at = None
    for i, ch in enumerate(text):
        if ch == "(":
            depth += 1
            if open_at is None:
                open_at = i
        elif ch == ")":
            if depth:
                depth -= 1
                if depth == 0 and open_at is not None and open_at < pos < i:
                    return (open_at, i)
                if depth == 0:
                    open_at = None
    return None


NOTE_IN_PARENS = re.compile(r"verified|announced|published|per site|site's own|all marked|tentative|to be confirmed", re.I)
GENERIC = {"", "both", "all", "deadline", "deadlines", "date", "passed", "extended"}


def parse_deadlines(field: str) -> list[dict]:
    """Split a free-text deadlines field into one chip per date it mentions.

    A segment can name several dates separated by commas (\"papers due 10 Sept
    2026 (passed), resubmission 3 Dec 2026\"), so every date match becomes its
    own chip and the label is the text that precedes it.
    """
    chips: list[dict] = []
    for seg in re.split(r";", field):
        seg = seg.strip()
        if not seg:
            continue
        found: list[tuple[int, int, str, str]] = []  # start, end, iso, precision
        for m in RE_FULL.finditer(seg):
            span = enclosing_paren(seg, m.start())
            if span and NOTE_IN_PARENS.search(seg[span[0]:span[1] + 1]):
                continue  # "(verified 22 Nov 2026)" is provenance, not a deadline
            try:
                iso = date(int(m.group("y")), month_num(m.group("mon")), int(m.group("d"))).isoformat()
            except ValueError:
                continue
            found.append((m.start(), m.end(), iso, "day"))
        covered = [(s, e) for s, e, _, _ in found]
        for m in RE_MONTH.finditer(seg):
            if any(s <= m.start() < e for s, e in covered):
                continue
            span = enclosing_paren(seg, m.start())
            if span and NOTE_IN_PARENS.search(seg[span[0]:span[1] + 1]):
                continue
            found.append((m.start(), m.end(), f"{int(m.group('y')):04d}-{month_num(m.group('mon')):02d}", "month"))

        if not found:
            label = clean_label(seg)
            if label:
                chips.append({"label": label, "date": None, "precision": "none", "note": ""})
            continue

        prev = 0
        for start, end, iso, precision in sorted(found):
            chunk = seg[prev:start]
            tail = re.split(r",", chunk)[-1]
            label = clean_label(tail)
            if label.lower() in GENERIC:
                label = "deadline"
            chips.append({"label": label, "date": iso, "precision": precision, "note": ""})
            prev = end
    return chips


def parse_ledger(text: str) -> tuple[list[dict], str]:
    sweep = ""
    rows: list[dict] = []
    for line in text.splitlines():
        if line.startswith("Last sweep:"):
            sweep = line[len("Last sweep:"):].strip()
            continue
        if not line.startswith("- "):
            continue
        parts = [p.strip() for p in line[2:].split(" | ")]
        if len(parts) < 5:
            continue
        while len(parts) < 6:
            parts.append("")
        venue, dates, what, dl, status_raw, url = parts[:6]
        status, status_note = parse_status(status_raw)
        rows.append({
            "venue": venue,
            "event_dates": dates,
            "what": what,
            "status": status,
            "status_note": status_note,
            "url": url,
            "deadlines": parse_deadlines(dl),
        })
    return rows, sweep


def ics_date(iso: str) -> str:
    if len(iso) == 10:
        return iso.replace("-", "")
    y, m = iso.split("-")
    return f"{y}{m}01"


def sweep_stamp(sweep: str) -> tuple[str, str]:
    """(ics DTSTAMP, human label) derived from the ledger's 'Last sweep' line.

    Both build outputs (page and calendar) key off the ledger, never the wall
    clock, so rebuilding an unchanged ledger is a no-op for version control.
    """
    m = re.match(r"(\d{4}-\d{2}-\d{2})\s+(\d{2}):(\d{2})(?:\s+([A-Za-z]{2,5}))?", sweep or "")
    if not m:
        return "19700101T000000Z", "unknown"
    day, hh, mm, tzname = m.group(1), m.group(2), m.group(3), (m.group(4) or "ET")
    y, mo, d = (int(x) for x in day.split("-"))
    try:
        local = datetime(y, mo, d, int(hh), int(mm), tzinfo=ZoneInfo("America/New_York"))
    except Exception:  # noqa: BLE001 - bad clock in the ledger is not fatal
        return "19700101T000000Z", f"{day} {hh}:{mm} {tzname}"
    return local.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ"), f"{day} {hh}:{mm} {tzname}"


def build_ics(rows: list[dict], stamp: str) -> str:
    lines = [
        "BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//CFP Tracker//EN",
        "CALSCALE:GREGORIAN", "METHOD:PUBLISH", "X-WR-CALNAME:CFP deadlines",
    ]
    for r in rows:
        for d in r["deadlines"]:
            if not d["date"]:
                continue
            ds = ics_date(d["date"])
            lines += [
                "BEGIN:VEVENT",
                f"UID:{re.sub(r'[^A-Za-z0-9]+', '-', r['venue'])}-{ds}@cfp-tracker",
                f"DTSTAMP:{stamp}",
                f"DTSTART;VALUE=DATE:{ds}",
                f"SUMMARY:{r['venue']} — {d['label']} [{r['status']}]",
                f"DESCRIPTION:{d['label']} ({d['precision']} precision). Status: {r['status_note']}. {r['what']}",
                f"URL:{r['url']}",
                "TRANSP:TRANSPARENT",
                "END:VEVENT",
            ]
    lines.append("END:VCALENDAR")
    return "\r\n".join(lines) + "\r\n"


def sweep_summary(sweep: str) -> tuple[str, str]:
    """(stats, headline) from the ledger's 'Last sweep' line.

    That line accumulates a rolling history ("... Previous: ... Previously: ...").
    The page only needs the counters plus the newest change, so the rest is
    dropped rather than dumped into the footer.
    """
    if not sweep:
        return "", ""
    m = re.search(r"\(([^)]*)\)", sweep)
    stats = ""
    if m:
        stats = m.group(1).split(";")[0].strip()
        stats = re.sub(r"\s*,\s*", ", ", stats)
    headline = ""
    if m:
        tail = sweep[m.end():].strip()
        tail = tail.split("Previous:")[0].strip(" ;—–-")
        headline = re.sub(r"\s+", " ", tail).lstrip(" .;:—–-")
    if len(headline) > 210:
        cut = headline[:210].rsplit(" ", 1)[0]
        headline = cut.rstrip(",;:.") + "…"
    return stats, headline


def main() -> int:
    if not LEDGER.exists():
        print(f"missing ledger: {LEDGER}", file=sys.stderr)
        return 1
    rows, sweep = parse_ledger(LEDGER.read_text(encoding="utf-8"))
    # Derive the build stamp from the ledger's sweep line so a rebuild with an
    # unchanged ledger produces a byte-identical page (no CI commit churn).
    ics_stamp, built = sweep_stamp(sweep)
    sweep_stats, sweep_latest = sweep_summary(sweep)
    payload = {"built": built, "sweep": sweep, "sweep_stats": sweep_stats,
               "sweep_latest": sweep_latest, "venues": rows}
    (OUT / "data.json").write_text(json.dumps(payload, indent=1, ensure_ascii=False), encoding="utf-8")
    (OUT / "events.ics").write_text(build_ics(rows, ics_stamp), encoding="utf-8")
    (OUT / "index.html").write_text(render_page(payload), encoding="utf-8")

    full = sum(1 for r in rows for d in r["deadlines"] if d["precision"] == "day")
    month = sum(1 for r in rows for d in r["deadlines"] if d["precision"] == "month")
    nodate = sum(1 for r in rows for d in r["deadlines"] if not d["date"])
    print(f"venues {len(rows)} | dated chips {full} day / {month} month / {nodate} undated")
    for r in rows[:3]:
        print(" ", r["venue"][:40], "->", [(d["label"][:18], d["date"]) for d in r["deadlines"]][:4])
    return 0


def render_page(payload: dict) -> str:
    data = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")
    return HTML_TEMPLATE.replace("/*__DATA__*/", data)


HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>CFP Tracker — music &amp; creative-tech deadlines</title>
<meta name="description" content="Open calls, papers and conference deadlines for music technology, creative AI and digital art venues.">
<style>
:root{
  --bg:#080d16; --panel:#0f1826; --panel-2:#131f31; --line:#1f2d42;
  --ink:#e8eef8; --dim:#93a4bd; --dim-2:#6b7d97;
  --ok:#34d399; --warn:#fbbf24; --hot:#fb7185; --info:#60a5fa;
}
*{box-sizing:border-box}
html{-webkit-text-size-adjust:100%}
body{
  margin:0; background:radial-gradient(1200px 600px at 20% -10%,#122036 0%,var(--bg) 55%) no-repeat, var(--bg);
  color:var(--ink); font:15px/1.5 ui-sans-serif,system-ui,-apple-system,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;
  padding:0 0 64px;
}
a{color:var(--info); text-decoration:none}
a:hover{text-decoration:underline}
.wrap{max-width:1120px; margin:0 auto; padding:0 18px}
header{padding:44px 0 18px}
h1{margin:0 0 6px; font-size:clamp(24px,4vw,34px); letter-spacing:-.02em}
.sub{color:var(--dim); margin:0; max-width:70ch}
.pulse{display:inline-block; width:10px; height:10px; border-radius:50%; background:var(--ok); box-shadow:0 0 0 4px rgba(52,211,153,.15); margin-right:8px; vertical-align:middle}
.bar{position:sticky; top:0; z-index:5; margin:22px 0 8px; padding:12px 0; background:linear-gradient(180deg,rgba(8,13,22,.98) 70%,rgba(8,13,22,0)); backdrop-filter:blur(6px)}
.controls{display:flex; flex-wrap:wrap; gap:10px; align-items:center}
input[type=search]{
  flex:1 1 260px; min-width:200px; padding:11px 14px; border-radius:10px; border:1px solid var(--line);
  background:var(--panel); color:var(--ink); font-size:14px; outline:none;
}
input[type=search]:focus{border-color:#2f4a6b; box-shadow:0 0 0 3px rgba(96,165,250,.15)}
.chip{
  border:1px solid var(--line); background:var(--panel); color:var(--dim); padding:9px 13px; border-radius:999px;
  cursor:pointer; font-size:13px; font-weight:600; letter-spacing:.01em; user-select:none;
}
.chip:hover{color:var(--ink); border-color:#33506f}
.chip[aria-pressed=true]{background:rgba(52,211,153,.14); border-color:rgba(52,211,153,.55); color:#a7f3d0}
.count{color:var(--dim-2); font-size:13px; margin-left:auto; white-space:nowrap}
.grid{display:grid; gap:12px; margin-top:14px}
.card{
  background:linear-gradient(180deg,var(--panel) 0%,var(--panel-2) 100%);
  border:1px solid var(--line); border-left:3px solid var(--dim-2);
  border-radius:12px; padding:16px 18px; display:grid; gap:8px;
}
.card.hot{border-left-color:var(--hot)} .card.warn{border-left-color:var(--warn)}
.card.ok{border-left-color:var(--ok)} .card.past{border-left-color:#3a4a61; opacity:.82}
.top{display:flex; flex-wrap:wrap; gap:8px 12px; align-items:baseline}
.venue{font-weight:700; font-size:16px; letter-spacing:-.01em; color:#f1f6ff}
.meta{color:var(--dim-2); font-size:13px}
.badge{font-size:11px; font-weight:700; letter-spacing:.06em; text-transform:uppercase; padding:3px 8px; border-radius:6px}
.badge.open{color:#a7f3d0; background:rgba(52,211,153,.13); border:1px solid rgba(52,211,153,.35)}
.badge.closed{color:#c3ccdb; background:rgba(148,163,184,.12); border:1px solid rgba(148,163,184,.28)}
.badge.unknown{color:#fcd34d; background:rgba(251,191,36,.1); border:1px solid rgba(251,191,36,.3)}
.dl{display:flex; flex-wrap:wrap; gap:6px}
.dl span{
  font-size:12.5px; padding:4px 9px; border-radius:7px; background:#0b1524; border:1px solid var(--line); color:#cbd8ea;
  font-variant-numeric:tabular-nums;
}
.dl span b{color:#fff; font-weight:600}
.dl span.d14{border-color:rgba(251,113,133,.5); background:rgba(251,113,133,.1)}
.dl span.d30{border-color:rgba(251,191,36,.45); background:rgba(251,191,36,.08)}
.dl span.pastd{color:#5f7793; opacity:.72}
.dl span.nodate{border-style:dashed; color:var(--dim-2)}
.what{color:var(--dim); font-size:13.5px}
footer{margin-top:34px; color:var(--dim-2); font-size:12.5px; border-top:1px solid var(--line); padding-top:14px; display:grid; gap:6px}
.empty{color:var(--dim-2); padding:28px 4px; font-size:14px}
.nextup{display:flex; flex-wrap:wrap; gap:8px; margin-top:16px}
.nextup a{
  font-size:13px; padding:7px 11px; border-radius:9px; border:1px solid var(--line);
  background:rgba(15,24,38,.85); color:#dbe6f5; text-decoration:none; display:inline-flex; gap:8px; align-items:baseline;
}
.nextup a:hover{border-color:#33506f; text-decoration:none}
.nextup a b{color:#fff}
.nextup a i{font-style:normal; color:var(--hot); font-variant-numeric:tabular-nums}
.nextup a.later i{color:var(--warn)}
.nextup .lbl{color:var(--dim-2); font-size:11px; letter-spacing:.09em; text-transform:uppercase; align-self:center; margin-right:2px}
@media (max-width:560px){
  header{padding:28px 0 10px} .card{padding:14px}
  .nextup{gap:6px}
  .nextup a{width:100%; justify-content:space-between}
  .nextup a i{margin-left:auto}
}
</style>
</head>
<body>
<div class="wrap">
<header>
  <h1><span class="pulse"></span>CFP Tracker</h1>
  <p class="sub">Open calls for music technology, creative AI, digital art and HCI venues — sorted by the next thing you'd actually miss. Countdowns are live; no need to wait for a rebuild.</p>
  <div class="nextup" id="nextup"></div>
</header>

<div class="bar">
  <div class="controls">
    <input id="q" type="search" placeholder="Search venue, track, city…" aria-label="Search">
    <button class="chip" data-f="open" aria-pressed="true">Open</button>
    <button class="chip" data-f="soon" aria-pressed="false">Closing ≤30d</button>
    <button class="chip" data-f="unknown" aria-pressed="false">Unknown</button>
    <button class="chip" data-f="all" aria-pressed="false">All</button>
    <span class="count" id="count"></span>
  </div>
</div>

<main class="grid" id="list"></main>

<footer>
  <div id="built"></div>
  <div id="sweep" style="max-width:90ch"></div>
  <div>Generated from a maintained ledger · <a href="data.json">data.json</a> · <a href="events.ics">calendar (.ics)</a></div>
</footer>
</div>

<script>
const DATA = /*__DATA__*/;
const MS_DAY = 86400000;
const today = new Date(); today.setHours(0,0,0,0);

const fmt = (iso, prec) => {
  if (!iso) return "";
  const [y,m,d] = iso.split("-").map(Number);
  const dt = new Date(y, m-1, d || 1);
  const opts = prec === "month" ? {month:"short", year:"numeric"} : {day:"numeric", month:"short", year:"numeric"};
  return dt.toLocaleDateString(undefined, opts);
};
const daysTo = iso => {
  const [y,m,d] = iso.split("-").map(Number);
  return Math.round((new Date(y, m-1, d || 1) - today) / MS_DAY);
};

// next upcoming dated deadline per venue
DATA.venues.forEach(v => {
  const upcoming = v.deadlines
    .filter(d => d.date && d.precision === "day")
    .map(d => ({...d, days: daysTo(d.date)}))
    .filter(d => d.days >= 0)
    .sort((a,b) => a.days - b.days);
  v.next = upcoming[0] || null;
  v.nextDays = v.next ? v.next.days : Infinity;
  v.haystack = [v.venue, v.event_dates, v.what, v.status_note, v.deadlines.map(d=>d.label).join(" ")]
    .join(" ").toLowerCase();
});

let filter = "open";
const el = id => document.getElementById(id);

function cardClass(v){
  if (v.status === "closed") return "past";
  if (!v.next) return v.status === "unknown" ? "" : "ok";
  if (v.nextDays <= 14) return "hot";
  if (v.nextDays <= 30) return "warn";
  return "ok";
}

function deadlineChip(d){
  if (!d.date) return `<span class="nodate">${esc(d.label)}</span>`;
  const days = d.precision === "day" ? daysTo(d.date) : null;
  let cls = "";
  if (days !== null && days < 0) cls = "pastd";
  else if (days !== null && days <= 14) cls = "d14";
  else if (days !== null && days <= 30) cls = "d30";
  const rel = days === null ? "" : days < 0 ? ` · ${-days}d ago` : days === 0 ? " · today" : ` · ${days}d`;
  return `<span class="${cls}">${esc(d.label)} <b>${fmt(d.date, d.precision)}</b>${rel}</span>`;
}

const esc = s => String(s).replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));

function render(){
  const q = el("q").value.trim().toLowerCase();
  const rows = DATA.venues.filter(v => {
    if (q && !v.haystack.includes(q)) return false;
    if (filter === "open")    return v.status === "open";
    if (filter === "unknown") return v.status === "unknown";
    if (filter === "soon")    return v.next && v.nextDays <= 30 && v.nextDays >= 0;
    return true;
  }).sort((a,b) => {
    if (a.nextDays !== b.nextDays) return a.nextDays - b.nextDays;
    return a.venue.localeCompare(b.venue);
  });

  el("count").textContent = `${rows.length} of ${DATA.venues.length} venues`;
  el("list").innerHTML = rows.length ? rows.map(v => `
    <article class="card ${cardClass(v)}">
      <div class="top">
        <span class="venue">${esc(v.venue)}</span>
        <span class="badge ${v.status}">${v.status}</span>
        <span class="meta">${esc(v.event_dates)}</span>
      </div>
      ${v.what ? `<div class="what">${esc(v.what)}</div>` : ""}
      <div class="dl">${v.deadlines.map(deadlineChip).join("")}</div>
      <div class="meta"><a href="${esc(v.url)}" rel="noopener" target="_blank">${esc(hostOf(v.url))}</a>${
        v.status_note && v.status_note.toLowerCase() !== v.status ? ` · ${esc(v.status_note)}` : ""}</div>
    </article>`).join("") : `<div class="empty">Nothing matches that filter.</div>`;
}

const hostOf = u => { try { return new URL(u).host.replace(/^www\./,""); } catch { return u; } };

document.querySelectorAll(".chip").forEach(b => b.addEventListener("click", () => {
  filter = b.dataset.f;
  document.querySelectorAll(".chip").forEach(o => o.setAttribute("aria-pressed", String(o === b)));
  render();
}));
el("q").addEventListener("input", render);

// "next up" strip: the three soonest dated deadlines on open venues
(function nextUp(){
  const all = [];
  DATA.venues.filter(v => v.status === "open").forEach(v => {
    v.deadlines.forEach(d => {
      if (!d.date || d.precision !== "day") return;
      const days = daysTo(d.date);
      if (days >= 0) all.push({venue: v.venue, label: d.label, date: d.date, days, url: v.url});
    });
  });
  all.sort((a,b) => a.days - b.days);
  const top = all.slice(0, 3);
  if (!top.length) return;
  el("nextup").innerHTML = `<span class="lbl">Next up</span>` + top.map(x =>
    `<a class="${x.days <= 14 ? "" : "later"}" href="${esc(x.url)}" target="_blank" rel="noopener">
       <b>${esc(x.venue)}</b> ${esc(x.label)} · ${fmt(x.date, "day")} <i>${x.days === 0 ? "today" : x.days + "d"}</i>
     </a>`).join("");
})();

el("built").textContent = `Ledger last swept ${DATA.built}${DATA.sweep_stats ? ` · ${DATA.sweep_stats}` : ""}. Countdowns recomputed in your browser on every visit.`;
el("sweep").textContent = DATA.sweep_latest ? `Latest change: ${DATA.sweep_latest}` : "";
render();
</script>
</body>
</html>
"""

if __name__ == "__main__":
    raise SystemExit(main())
