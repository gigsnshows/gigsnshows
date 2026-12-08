#!/usr/bin/env python3
"""
Read sources.yaml, pull listings from every source, merge, dedupe, and write
data/events.json for the dashboard.

    python run.py                 normal run
    python run.py --dry-run       show counts, don't write
    python run.py --only District only run sources whose name contains this (wherever it runs)
    python run.py --refilter      read nothing: re-apply the current rules (not-a-show list, categories) to the published listings
    python run.py --remerge       re-merge this machine's last results into the current
                                  events.json (after another collector uploaded first)
"""

import json
import statistics
import subprocess
import unicodedata
import os
import re
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path

import yaml

import health
from scrapers import base, parsers
import movies
from scrapers.base import NOT_SHOWS, fix_category, get_html, now_iso
from scrapers import seo, sharepages
from scrapers.genres import catalog, language, languages, tag
from scrapers.parsers import COVERAGE, PARSERS

# Which machine this run is on: "aws" (the Lightsail server), "mac" or "github" (Actions).
# Some sites refuse some of them, so each source's `runs_on` in sources.yaml says where it's read.
# "proxy" is the AWS server's second collector, which reads sources that refuse cloud addresses through a proxy.
WHERE = os.environ.get("COLLECTOR") or ("github" if os.environ.get("GITHUB_ACTIONS") == "true" else "mac")
DEFAULT_RUNS_ON = ["aws", "github"]

ROOT = Path(__file__).parent
OUT = ROOT / "data" / "events.json"
FRESH = ROOT / "data" / ".fresh.json"  # this machine's latest results, kept for --remerge (not committed)


def as_list(v):
    return v if isinstance(v, list) else [v]


def expand(src):
    """
    Turn a source block into concrete entries. Each entry carries a list of
    candidate URLs (slugs in sources.yaml may be lists); the first candidate
    that yields events wins.
    """
    if "urls" in src:
        return [{**u, "urls": [u["url"]]} for u in src["urls"]]
    cats = src.get("categories") or {None: ""}
    out = []
    for city, cslugs in src.get("cities", {}).items():
        for cat, catslugs in cats.items():
            urls = [src["url"].format(city=c, category=k) for c in as_list(cslugs) for k in as_list(catslugs)]
            out.append({"urls": urls, "city": city, "category": cat})
    return out


def drop_tour_hubs(events):
    """
    BookMyShow lists a touring act's general page ("...-india-tour/<id>") under every city, each copy with the
    tour's FIRST date. When the tour also has a page per city, those carry the real dates and the general
    page's copies are wrong, so they're dropped (Diljit's tour: 21 Nov is Ahmedabad's date, but it showed for
    Mumbai, whose show is 27 Nov). A general page with no per-city pages is kept: it's all we know.
    """
    norm = lambda s: re.sub(r"[^a-z0-9]", "", (s or "").lower())  # noqa: E731
    cities = defaultdict(set)
    titles = defaultdict(set)
    dates = defaultdict(set)
    for e in events:
        cities[(e["source"], e["url"])].add(e["city"])
        titles[(e["source"], e["url"])].add(norm(e["title"]))
        dates[(e["source"], e["url"])].add(e["date"])
    hubs = set()
    for key, cs in cities.items():
        if len(cs) < 2 or len(dates[key]) > 1:  # copies of a general page all carry the tour's first date; a page with different dates per city is real
            continue
        src, url = key
        if any(e["source"] == src and e["url"] != url and any(t and norm(e["title"]).startswith(t) for t in titles[key]) for e in events):
            hubs.add(key)
    if hubs:
        gone = [e for e in events if (e["source"], e["url"]) in hubs]
        print(f"\nDropped {len(gone)} copies of {len(hubs)} general tour page(s) that have their own city pages: "
              + "; ".join(sorted({e["title"] for e in gone})))
    return [e for e in events if (e["source"], e["url"]) not in hubs]


def _same_show_key(e):
    """The same night, city and title (letters and digits only): two platforms often spell the venue differently, which gave the show two ids."""
    return (e["date"], e["city"], re.sub(r"[^a-z0-9]", "", e["title"].lower()))


# A club with one stage runs one show at a time: the same club, night and start time is the same show, whatever each
# platform calls it ("Kullu being Kullu" on the club's sheet, "Kullu being Kullu ft. Aaditya Kulshreshth: KCC" on District).
ONE_STAGE = [("khar-comedy-club", re.compile(r"^khar comedy club\b", re.I))]


def _slot_key(e):
    for key, rx in ONE_STAGE:
        if e.get("time") and rx.search(e.get("venue") or ""):
            return (key, e["date"], e["time"])
    return None


def dedupe(events):
    """Same show on two platforms -> one entry that remembers every source."""
    merged, same = {}, {}
    for e in events:
        twin = same.get(_same_show_key(e)) or (same.get(_slot_key(e)) if _slot_key(e) else None)
        if twin is not None and twin["id"] != e["id"]:
            e = {**e, "id": twin["id"]}  # fold it into the entry we already have
        if e["id"] in merged:
            m = merged[e["id"]]
            if e["source"] not in m["sources"]:
                m["sources"].append(e["source"])
                m["links"][e["source"]] = e["url"]
            m["image"] = m["image"] or e["image"]
            m["price_from"] = m["price_from"] or e["price_from"]
            for k in ("end", "on_sale", "organizer", "organizer_url"):  # facts one platform states and the other doesn't
                if e.get(k) and not m.get(k):
                    m[k] = e[k]
            m["lang"] = m.get("lang", []) + [x for x in e.get("lang", []) if x not in m.get("lang", [])]
        else:
            e["sources"] = [e["source"]]
            e["links"] = {e["source"]: e["url"]}
            merged[e["id"]] = e
            same.setdefault(_same_show_key(e), e)
            if _slot_key(e):
                same.setdefault(_slot_key(e), e)
    return list(merged.values())


SHORT_READ = "all cities (short read)"
SHORT_SHARE = 0.5  # under half the usual count is a short read
# BookMyShow moved from the Mac to the server on 3 Dec; the server's memory of BookMyShow's pages is still filling up
# (it read 426 shows against the Mac's usual 821), so until it does, anything under 80% of usual keeps the earlier shows.
SOURCE_SHORT_SHARE = {"BookMyShow": 0.8}


def short_reads(collected, ran):
    """{source: (shows read now, usual)} for sources read this run that brought back under half their usual count.
    "Usual" is the median of the source's recent runs (health.json); a source needs a few runs and 20+ shows first."""
    recent = {k: v.get("recent", []) for k, v in health.load().get("sources", {}).items()}
    got = {}
    for e in collected:
        got[e["source"]] = got.get(e["source"], 0) + 1
    out = {}
    for name in ran:
        base = recent.get(name, [])
        if len(base) < 3 or name not in got:  # nothing at all is handled as "no fresh results" below
            continue
        usual = statistics.median(base)
        share = SOURCE_SHORT_SHARE.get(name, SHORT_SHARE)
        if usual >= 20 and got[name] < share * usual:
            out[name] = (got[name], usual)
    return out


REPORTS = ROOT / "data" / "collect-report"


def write_report(report):
    """What this machine read from BookMyShow on this run, city by city, and the proxy data it used, kept in the repo
    (data/collect-report/<machine>.json) so the server's proxied trial can be compared with the Mac from anywhere,
    without logging in to either. Counts only, no show data."""
    REPORTS.mkdir(parents=True, exist_ok=True)
    path = REPORTS / f"{WHERE}.json"
    try:
        old = json.loads(path.read_text())
    except (OSError, ValueError):
        old = {}
    runs = ([{"at": now_iso(), "sources": report,
              "proxy_mb": round(sum(r.get("proxy_mb", 0) for r in report.values()), 1)}] + old.get("runs", []))[:9]
    path.write_text(json.dumps({"machine": WHERE, "runs": runs}, indent=1, ensure_ascii=False))


def main(dry_run=False, only=None, remerge=False, refilter=False):
    sources = yaml.safe_load((ROOT / "sources.yaml").read_text())
    # While the proxied collector is on trial (no source lists "proxy" in its runs_on yet), it only reports what it
    # read and the proxy data it used; the listings stay as the source's own collector (the Mac) last left them.
    # A short read through the proxy must never replace a full one.
    if WHERE == "proxy" and not any("proxy" in s.get("runs_on", []) for s in sources if s.get("proxy")):
        print("Proxied collector on trial: reading and reporting only; the listings are not changed.")
        dry_run = True
    if WHERE == "proxy" and not os.environ.get("GNS_BMS_PAGES"):
        # the proxied collector's reading progress (which BookMyShow pages it has read, and their shows) stays on the
        # server, outside the clone that every run resets: kept from the trial on, so it carries on where the trial was
        parsers.BMS_PAGES = Path.home() / ".gns-bms-pages-trial.json"
    today = date.today().isoformat()
    collected, failed, ran = [], {}, []  # failed: source -> cities whose pages all came back empty; ran: sources read
    if remerge and dry_run:  # a trial run that lost the race to upload: its report went with the reset, and it has nothing to merge
        print("Trial run: nothing to merge.")
        return
    report = {}  # BookMyShow sources: what this machine read, city by city, and the proxy data it took (see write_report)
    if remerge:
        fresh = json.loads(FRESH.read_text())
        collected, failed, ran = fresh["events"], {k: set(v) for k, v in fresh["failed"].items()}, fresh.get("ran", [])

    if not refilter:  # films in cinemas: their own list (data/movies.json), one entry per film per city
        used_before = base.PROXY_BYTES
        reads = movies.run(sources, WHERE, get_html, dry_run=dry_run, remerge=remerge, only=only, set_proxy=base.set_proxy)
        bms = (reads or {}).get("BookMyShow") if not remerge else None
        if bms and base.PROXY_BYTES > used_before:  # in the BookMyShow report too: films by city and the proxy data they took
            report["BookMyShow Movies"] = {"total": sum(len(v) for v in bms.values()), "cities": {c: len(v) for c, v in bms.items()},
                                           "proxy_mb": round((base.PROXY_BYTES - used_before) / 1e6, 1)}
    sources = [s for s in sources if not s.get("movies")]
    for src in [] if (remerge or refilter) else sources:  # --refilter reads nothing: it re-applies today's rules to the listings already published
        if only and only.lower() not in src["name"].lower():
            continue
        runs_on = src.get("runs_on", DEFAULT_RUNS_ON)
        if not only and WHERE not in runs_on and not (WHERE == "proxy" and src.get("proxy")):
            print(f"\n{src['name']}  (skipped here on {WHERE}; read on {' and '.join(runs_on)})")
            continue
        proxy = None
        if src.get("proxy") and WHERE == "proxy":  # the server's proxied collector: this source's pages go through the proxy
            proxy = os.environ.get(src["proxy"])
            if not proxy:
                print(f"\n{src['name']}  (skipped: {src['proxy']} is not set on this machine, so there is no proxy to read it through)")
                continue
        parser = PARSERS[src.get("parser", "jsonld")]
        if src["name"] not in ran:
            ran.append(src["name"])
        print(f"\n{src['name']}  ({src.get('parser', 'jsonld')}{', rendered' if src.get('render') else ''})")
        tried, ok = set(), set()
        base.set_proxy(proxy)
        used_before = base.PROXY_BYTES
        if src.get("warmup"):  # a first, ordinary visit to the site's front page; BookMyShow's first listing of a morning run came back empty without it
            get_html(src["warmup"], True, 6000, delay=src.get("crawl_delay", 0))
        for entry in expand(src):
            city, cat = entry.get("city"), entry.get("category")
            evs = []
            for url in entry["urls"]:
                print(f"  {city or '-':10} {cat or 'all':8} {url}")
                html = get_html(url, src.get("render", False), src.get("wait_ms", 2500),
                                delay=src.get("crawl_delay", 0), lean=src.get("lean_listing", False))
                if not html and src.get("parser") == "bms_sitemap":  # one more try at BookMyShow's page index before falling back on memory
                    html = get_html(url, src.get("render", False), src.get("wait_ms", 2500) * 2, delay=src.get("crawl_delay", 0))
                try:
                    evs = parser(html, url, src, entry) if html or src.get("parser") == "bms_sitemap" else []
                except Exception as exc:  # noqa: BLE001
                    print(f"  ! parser error: {exc}")
                    evs = []
                if not evs and src.get("render") and src.get("parser", "jsonld") == "jsonld":
                    # a rendered listing that came back empty is usually a slow or half-loaded page: one more look, waiting longer
                    print("      nothing on the page; looking again, waiting longer")
                    html = get_html(url, True, src.get("wait_ms", 2500) * 3, delay=src.get("crawl_delay", 0))
                    try:
                        evs = parser(html, url, src, entry) if html else []
                    except Exception as exc:  # noqa: BLE001
                        print(f"  ! parser error: {exc}")
                        evs = []
                if not html and not evs:
                    continue
                print(f"      -> {len(evs)} events")
                if evs:
                    break
            collected.extend(evs)
            if src.get("proxy"):
                r = report.setdefault(src["name"], {"total": 0, "cities": {}})
                r["total"] += len(evs)
                r["cities"][city or "-"] = r["cities"].get(city or "-", 0) + len(evs)
            tried.add(city)
            if evs:
                ok.add(city)
        # Per city only for sources read city by city: a site that starts refusing partway
        # through a run (BookMyShow, after a few cities) shouldn't wipe the cities it didn't answer.
        base.set_proxy(None)
        if proxy:
            print(f"  proxy data used: {(base.PROXY_BYTES - used_before) / 1e6:.1f} MB")
            report.setdefault(src["name"], {"total": 0, "cities": {}})["proxy_mb"] = round((base.PROXY_BYTES - used_before) / 1e6, 1)
        if "cities" in src and ok and tried - ok:
            failed[src["name"]] = tried - ok
            print(f"  (no results for {', '.join(sorted(tried - ok))}; keeping their earlier shows)")
    if report and not remerge and not refilter and not only:
        write_report(report)
    if not remerge and not refilter and not dry_run:
        FRESH.write_text(json.dumps({"events": collected, "failed": {k: sorted(v) for k, v in failed.items()}, "ran": ran},
                                    ensure_ascii=False))

    previous = json.loads(OUT.read_text()) if OUT.exists() else {}
    is_sample = str(previous.get("updated_at", "")).startswith("SAMPLE")

    # A short read never replaces a full one: a source that brought back well under its usual number of shows (a
    # blocked or half-loaded page, a misbehaving collector) adds what it found and keeps its earlier shows too.
    short = short_reads(collected, ran)
    for name, (got, usual) in short.items():
        failed.setdefault(name, set()).add(SHORT_READ)
        print(f"  {name}: {got} shows, well under its usual {usual:.0f}; keeping its earlier shows as well")

    # A source that came back empty (blocked, down, or skipped here) keeps its last known
    # upcoming shows rather than vanishing from the dashboard; so does a city it didn't answer.
    refreshed = {e["source"] for e in collected}
    stale = {s["name"] for s in sources} - refreshed
    covered = lambda src, e: src in refreshed and src not in short and e["city"] not in failed.get(src, ())  # noqa: E731
    carried = [] if is_sample else [
        e for e in previous.get("events", [])
        if e["date"] >= today and not any(covered(src, e) for src in e.get("sources", [e["source"]]))
        and not NOT_SHOWS.search(e["title"])
    ]
    for e in carried:
        e.pop("sources", None)
        e.pop("links", None)
    if stale:
        print(f"\nNo fresh results from: {', '.join(sorted(stale))} — keeping {len(carried)} of their earlier upcoming shows")

    upcoming = drop_tour_hubs([fix_category(e) for e in [*(e for e in collected if e["date"] >= today and not NOT_SHOWS.search(e["title"])), *carried]])
    merged = dedupe(upcoming)
    merged.sort(key=lambda e: (e["date"], e["time"]))
    print(f"\n{len(collected)} scraped + {len(carried)} kept -> {len(merged)} unique upcoming events")

    if dry_run:
        return
    # What each source returned this time, for the scheduled health check (even when it's nothing).
    if not refilter:
        health.record(ran, collected, failed, today, WHERE, len(merged), COVERAGE)
    if not merged:
        print("Nothing found; leaving the existing events.json untouched.")
        return

    # first_seen powers the dashboard's "New" tray: a show keeps the date it first showed
    # up in this file; one that's genuinely new today gets stamped with today.
    fallback_seen = today if is_sample else str(previous.get("updated_at", today))[:10]
    prev_seen = {} if is_sample else {e["id"]: e.get("first_seen", fallback_seen) for e in previous.get("events", [])}
    for e in merged:
        e["first_seen"] = prev_seen.get(e["id"], today)
        if "lang" not in e:  # shows carried over from before languages were read: re-tag them
            e["lang"] = language(e["category"], e["title"], e.get("about", ""), e["venue"])
            e["genres"] = tag(e["category"], e["title"], f"{e.get('about', '')} {e['venue']}", e["lang"])

    OUT.parent.mkdir(exist_ok=True)
    cities = sorted({e["city"] for e in merged})
    OUT.write_text(json.dumps({"updated_at": previous.get("updated_at", now_iso()) if refilter else now_iso(), "cities": cities, "genres": catalog(), "languages": languages(),
                               "count": len(merged), "events": merged}, indent=2, ensure_ascii=False))
    print(f"wrote {OUT}")
    print(f"wrote {write_city_files(json.loads(OUT.read_text()), OUT.parent / 'city')} city files to {OUT.parent / 'city'}")
    if WHERE in ("aws", "proxy") and not dry_run:
        print(f"trending: {write_trending(merged, OUT.parent / 'trending.json')}")
    cname = ROOT / "CNAME"
    sharepages.write(merged, ROOT, f"https://{cname.read_text().strip()}" if cname.exists() else "")
    print(f"wrote share pages to {ROOT / 's'}")
    n_shows, n_cities = seo.write(merged, ROOT, today)
    print(f"wrote {n_shows} show pages, {n_cities} city pages, sitemap.xml and robots.txt")


# ---------- shared learning: what everyone taps, for "Trending" and "people also looked at" ----------
# The page sends anonymous signals to our own cookie-free counter (the wallet server on this machine), as
# "ticket:<kind>-<show>" so the counter keeps them with no change to it: t = went to book, v = saved or shared,
# o = opened, m = a film tapped through to book, p-<a>-<b> = two shows looked at in one visit. <show> is an 8-hex
# hash of the show's name and city (fnv8, the same on the page), so it holds across dates and the sellers' ID churn.
SIGNAL = re.compile(r"^([tovm])-([0-9a-f]{8})$")
PAIR = re.compile(r"^p-([0-9a-f]{8})-([0-9a-f]{8})$")
SIGNAL_WEIGHT = {"t": 3, "v": 2, "o": 1, "m": 3}
TREND_DAYS, TREND_HALF_LIFE = 14, 3.0


def fnv8(text):
    h = 0x811C9DC5
    for ch in text:
        h ^= ord(ch)
        h = (h * 0x01000193) & 0xFFFFFFFF
    return f"{h:08x}"


def show_sig(e):
    key = re.sub(r"[^a-z0-9]", "", re.sub(r"\|.*$", "", e["title"].lower()))
    return fnv8(f"{key}|{e['city']}")


def film_sig(m):
    t = unicodedata.normalize("NFD", str(m.get("title") or "").lower())
    t = re.sub(r"[\u0300-\u036f]", "", t)
    t = re.sub(r"[^a-z0-9\u0900-\u097f]+", " ", t).strip()
    return fnv8(f"{t}|{m.get('city', '')}")


def read_counter(days=TREND_DAYS):
    """The visit counter's daily totals, {day: {kind: {key: n}}}, read with the counter's own code on this machine."""
    home = Path.home() / "wallet-server"
    if not (home / "counts.py").exists():
        return None
    py = home / ".venv" / "bin" / "python"
    env = {**os.environ, "DB_PATH": str(home / "data" / "wallet.db")}
    out = subprocess.run([str(py) if py.exists() else sys.executable, "-c",
                          f"import json, counts; print(json.dumps(counts.report({days})))"],
                         cwd=home, env=env, capture_output=True, text=True, timeout=120)
    if out.returncode:
        return {"_error": out.stderr.strip()[-300:] or f"exit {out.returncode}"}
    try:
        return json.loads(out.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return {"_error": f"unexpected output: {out.stdout.strip()[-200:]}"}


def trending(report, events, films, today):
    """Scores from the counter's daily totals: each signal weighted by kind and halved every three days."""
    shows, movies, pairs = {}, {}, {}
    for day, kinds in (report or {}).items():
        try:
            age = (date.fromisoformat(today) - date.fromisoformat(day[:10])).days
        except ValueError:
            continue
        if age < 0 or age > TREND_DAYS:
            continue
        fade = 0.5 ** (age / TREND_HALF_LIFE)
        for key, n in (kinds.get("ticket") or {}).items():
            if m := SIGNAL.match(key):
                target = movies if m.group(1) == "m" else shows
                target[m.group(2)] = target.get(m.group(2), 0) + SIGNAL_WEIGHT[m.group(1)] * n * fade
            elif m := PAIR.match(key):
                a, b = m.groups()
                for x, y in ((a, b), (b, a)):
                    pairs.setdefault(x, {})[y] = pairs.setdefault(x, {}).get(y, 0) + n * fade
    live = {show_sig(e) for e in events}
    live_films = {film_sig(m) for m in films}
    r2 = lambda v: round(v, 2)  # noqa: E731
    return {
        "shows": {k: r2(v) for k, v in sorted(shows.items()) if k in live and v >= 0.5},
        "movies": {k: r2(v) for k, v in sorted(movies.items()) if k in live_films and v >= 0.5},
        "pairs": {k: {y: r2(n) for y, n in sorted(v.items(), key=lambda kv: -kv[1])[:8] if y in live}
                  for k, v in sorted(pairs.items()) if k in live and any(y in live for y in v)},
    }


def write_trending(events, path):
    report = read_counter()
    if report is None:
        return "no counter here; left as it was"
    # what the counter held, so a run's result can be seen in the file itself (the collector's log isn't kept)
    if "_error" in report:
        status = f"counter not readable: {report['_error']}"
        report = {}
    else:
        keys = [k for kinds in report.values() if isinstance(kinds, dict) for k in (kinds.get("ticket") or {})]
        status = (f"read {len(report)} days; {sum(1 for k in keys if SIGNAL.match(k) or PAIR.match(k))} signal entries, "
                  f"{len(keys)} ticket entries in all")
    films = []
    try:
        films = json.loads((path.parent / "movies.json").read_text()).get("movies", [])
    except (OSError, ValueError):
        pass
    body = trending(report, events, films, date.today().isoformat())
    old = {}
    try:
        old = json.loads(path.read_text())
    except (OSError, ValueError):
        pass
    if {k: old.get(k) for k in body} != body or old.get("status") != status:
        path.write_text(json.dumps({"updated_at": now_iso(), "status": status, "half_life_days": TREND_HALF_LIFE, **body},
                                   separators=(",", ":")))
    return f"{status}: {len(body['shows'])} shows, {len(body['movies'])} films, {len(body['pairs'])} with 'also looked at'"


def write_city_files(listing, folder):
    """One small file per city (data/city/<slug>.json) so the app's first screen only downloads the chosen city's shows
    instead of all of India; the full events.json is fetched later, only when it's needed. Each file carries the
    same headings as events.json plus how many shows every city has (for the city menu) and "partial": true."""
    folder.mkdir(parents=True, exist_ok=True)
    counts = {}
    for e in listing["events"]:
        counts[e["city"]] = counts.get(e["city"], 0) + 1
    head = {k: v for k, v in listing.items() if k != "events"}
    keep = set()
    for city in listing["cities"]:
        name = seo.slug(city) + ".json"
        keep.add(name)
        events = [e for e in listing["events"] if e["city"] == city]
        body = {**head, "partial": True, "city": city, "city_counts": counts, "count": len(events), "events": events}
        (folder / name).write_text(json.dumps(body, ensure_ascii=False, separators=(",", ":")))
    for old in folder.glob("*.json"):  # a city with no shows left
        if old.name not in keep:
            old.unlink()
    return len(keep)


if __name__ == "__main__":
    args = sys.argv[1:]
    only = args[args.index("--only") + 1] if "--only" in args else None
    main(dry_run="--dry-run" in args, only=only, remerge="--remerge" in args, refilter="--refilter" in args)
    # Everything is written by now. On the Mac the rendering browser's helper process once never exited and the run sat for 40 minutes
    # without uploading anything, so leave without waiting for it.
    sys.stdout.flush(); sys.stderr.flush()
    os._exit(0)
