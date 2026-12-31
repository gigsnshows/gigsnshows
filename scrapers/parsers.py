"""
Parsers turn one page into a list of events. Each takes (html, page_url, src, entry)
where `src` is the source block from sources.yaml and `entry` is the expanded
{url, city, category} being processed.

To support a new site layout, add a function here and register it in PARSERS.
"""

import csv
import io
import json
import os
import re
from datetime import date, datetime, timedelta
from pathlib import Path

from bs4 import BeautifulSoup

from .base import (collect_links, event, extract_jsonld_events, fetch, get_html, make_id, reset_browser, guess_category,
                   jsonld_to_event, labelled_event, meta_event, parse_date, summary)
from .cities import detect_city, nearest_city
from .genres import language

_visited = set()  # detail pages already read this run (same event linked from several city pages)

DATE_RE = re.compile(
    r"^(?:(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)[a-z]*,?\s+)?\d{1,2}\s+[A-Z][a-z]{2,8}(?:\s+20\d{2})?", re.I
)
DAY_WORD_RE = re.compile(r"\b(Mon|Tue|Wed|Thu|Fri|Sat|Sun)\b")


# ---------------------------------------------------------------- generic

_returned = set()  # ids of the BookMyShow-style event pages ("ET00515069") returned this run
COVERAGE = {}  # per sitemap reader: pages listed, pages still to read, well-known acts' pages still to read; run.py records it


def _page_id(url):
    m = re.search(r"/(et[0-9a-z]{6,12})/?(?:[?#].*)?$", (url or "").lower())
    return m.group(1) if m else None


def parse_jsonld(html, page_url, src, entry):
    nodes = extract_jsonld_events(html)
    evs = [jsonld_to_event(n, src["name"], entry.get("city"), entry.get("category"), page_url,
                           default=src.get("default_category")) for n in nodes]
    evs = [e for e in evs if e]
    _returned.update(i for i in (_page_id(e["url"]) for e in evs) if i)
    return evs


def parse_detail_pages(html, page_url, src, entry):
    """Collect event links from a listing page, then read each event's own page."""
    pattern = src.get("link_pattern", "/event")
    found = collect_links(html, page_url, pattern)
    # A rendered listing sometimes comes back before its shows have appeared: about half of BookMyShow's Hyderabad, Chennai and
    # Kolkata plays pages did, run after run, so those cities were reported as failed. Look again, waiting longer, before giving up.
    for attempt in (1, 2):
        if found or not src.get("render"):
            break
        print(f"      no event links on the page yet; looking again, waiting longer ({attempt} of 2)")
        if attempt == 2:
            reset_browser()  # last try: a brand-new browser, in case this one has been flagged
        html = get_html(page_url, True, src.get("wait_ms", 2500) * (attempt + 2), delay=src.get("crawl_delay", 0)) or ""
        found = collect_links(html, page_url, pattern)
    links = [l for l in found if l not in _visited]
    limit = src.get("max_pages", 60)
    print(f"      {len(links)} new event links found" + (f", reading first {limit}" if len(links) > limit else ""))
    out = []
    keep_days = src.get("detail_days", 0)  # a show's page read within this many days isn't read again; its shows are reused
    memory = _detail_memory() if keep_days else {}
    today = date.today()
    reused = 0
    renders, misses = 0, (_render_misses() if src.get("render_fallback") else {})
    fallback_hits = misses.pop("__read__", {}) if src.get("render_fallback") else {}
    for link in links[:limit]:
        _visited.add(link)
        seen = memory.get(link)
        if seen and (today - date.fromisoformat(seen["t"])).days < keep_days:
            evs = [e for e in seen["e"] if e.get("date", "") >= today.isoformat()]
            _returned.update(i for i in (_page_id(e["url"]) for e in evs) if i)
            out.extend(evs)
            reused += 1
            continue
        page = get_html(link, src.get("render_details", False), src.get("wait_ms", 2500), scroll=False,
                        delay=src.get("crawl_delay", 0), lean=True)
        if not page:
            continue
        evs = parse_jsonld(page, link, src, entry)
        if not evs:
            ev = meta_event(page, src["name"], entry.get("city"), entry.get("category"), link,
                            default=src.get("default_category"))
            evs = [ev] if ev else []
        kept = fallback_hits.get(link) if not evs and src.get("render_fallback") else None
        if kept and (today - date.fromisoformat(kept["t"])).days < 3:
            # read fully loaded in the last 3 days: reuse it, so known pages don't take the few page loads a run has
            evs = [e for e in kept["e"] if e.get("date", "") >= today.isoformat()]
        if not evs and src.get("render_fallback") and renders < src.get("render_fallback") and \
                misses.get(link, "") < (today - timedelta(days=7)).isoformat():
            # The page names its date only once its scripts run (no JSON-LD yet): open it fully and read its labelled fields.
            renders += 1
            full = get_html(link, True, src.get("wait_ms", 2500) * 2, scroll=False, delay=src.get("crawl_delay", 0)) or ""
            evs = parse_jsonld(full, link, src, entry) if full else []
            if full and not evs:
                ev = labelled_event(full, src["name"], entry.get("city"), entry.get("category"), link,
                                    default=src.get("default_category"))
                evs = [ev] if ev else []
            if evs:
                misses.pop(link, None)
                fallback_hits[link] = {"t": today.isoformat(), "e": evs}
                print(f"      read once fully loaded: {evs[0]['title']} ({evs[0]['date']})")
            else:
                misses[link] = today.isoformat()
        if keep_days and evs:
            memory[link] = {"t": today.isoformat(), "e": evs}
        out.extend(evs)
    if keep_days:
        if reused:
            print(f"      {reused} of these read in the last {keep_days} days; their shows reused")
        _save_detail_memory(memory)
    if src.get("render_fallback"):
        live = (today - timedelta(days=14)).isoformat()
        misses["__read__"] = {k: v for k, v in fallback_hits.items() if v["t"] >= live}
        _save_render_misses(misses, today)
    return out


# Show pages that, even fully loaded, named no date: not opened again for a week, so past shows still in a sitemap don't
# use up the fallback's few slow page loads every run.
def _render_misses_path():
    return BMS_PAGES.with_name("render-misses.json")


def _render_misses():
    try:
        return json.loads(_render_misses_path().read_text())
    except (OSError, ValueError):
        return {}


def _save_render_misses(misses, today):
    keep = (today - timedelta(days=30)).isoformat()
    try:
        _render_misses_path().write_text(json.dumps({k: v for k, v in misses.items() if k == "__read__" or v >= keep},
                                                    sort_keys=True, indent=0))
    except OSError:
        pass


# Shows read off BookMyShow's event pages (plays, sports), kept next to the sitemap's memory: a page read in the last few days
# (`detail_days` in sources.yaml) isn't read again, which saves most of the proxy data and time. Pages not read for two weeks go.
def _detail_path():
    return BMS_PAGES.with_name(BMS_PAGES.stem + "-details.json")


def _detail_memory():
    try:
        return json.loads(_detail_path().read_text())
    except (OSError, ValueError):
        return {}


def _save_detail_memory(memory):
    cutoff = (date.today() - timedelta(days=14)).isoformat()
    try:
        _detail_path().write_text(json.dumps({u: v for u, v in memory.items() if v["t"] >= cutoff},
                                             ensure_ascii=False, separators=(",", ":")))
    except OSError as exc:
        print(f"      ! couldn't save {_detail_path().name}: {exc}")


# ---------------------------------------------------------------- district.in

_district_abouts = {}  # event URL -> description; a show often appears on several listing pages
_district_listed = set()  # event pages the listing parser returned this run


def _district_about(href, src):
    """The show's own description (listing cards carry only a title), for genre tagging."""
    if href not in _district_abouts:
        page = get_html(href, delay=src.get("crawl_delay", 0))
        nodes = extract_jsonld_events(page) if page else []
        _district_abouts[href] = " ".join(n.get("description") or "" for n in nodes)[:1500]
    return _district_abouts[href]


def parse_district(html, page_url, src, entry):
    """
    Listing pages at /activities/<category>-in-<city>. Each card is an <a> to
    /events/<name>-<mon><dd>-<yyyy>-buy-tickets containing an image and lines for
    the date, title, venue and price — in no fixed order from card to card.
    """
    soup = BeautifulSoup(html, "lxml")
    out, seen = [], set()
    for a in soup.select('a[href*="-buy-tickets"]'):
        href = a["href"]
        if href in seen:
            continue
        seen.add(href)
        if not href.startswith("http"):
            href = "https://www.district.in" + href
        _district_listed.add(href)
        strings = [s.strip() for s in a.stripped_strings if s.strip()]
        img = a.find("img")
        date_txt = next((s for s in strings if DATE_RE.match(s)), "")
        if not date_txt or "Every" in date_txt:
            continue  # recurring bar nights / undated announcements
        price = next((s for s in strings if "₹" in s), None)
        others = [s for s in strings if s != date_txt and s != price and not DATE_RE.match(s)]
        # Cards without image alt text: the title is whichever line best matches the event's URL slug.
        slug = re.sub(r"(-[a-z]{3}\d{1,2}-\d{4})?-buy-tickets$", "", href.rstrip("/").rsplit("/", 1)[-1])
        slug_words = set(slug.split("-"))
        title = ((img.get("alt") or "").strip() if img else "") or max(
            others, key=lambda s: len(slug_words & set(re.findall(r"[a-z0-9]+", s.lower()))), default="")
        place = next((s for s in others if s != title and "," in s), "")
        venue = place.rsplit(",", 1)[0].strip()
        day, time = parse_date(date_txt)
        image = None
        if img:
            image = img.get("src") or img.get("data-src")
        about = _district_about(href, src) if src.get("details") else ""
        ev = event(title, day, src["name"], entry.get("city"), entry.get("category"),
                   venue, time, price, href, image, place=place, hint=about)
        if ev:
            out.append(ev)
    return out


# ---------------------------------------------------------------- district.in: every event in its sitemap
#
# A District listing page shows at most 24 shows for a city and kind, whatever else is on, so big concerts (A. R.
# Rahman's Wonderment Tour in Mumbai and Delhi) can be missing from every listing page. District also publishes a
# sitemap of every event page; each page carries the show as schema.org JSON-LD. This reads those pages.
#
# About 1,600 pages in the sitemap aren't already over, so what's been read is remembered in
# data/district_pages.json (page URL -> its sitemap date and the shows found there). A page is read again only if
# it's new, or it was a show and its sitemap date has changed. At most `max_pages` new pages are read per run,
# newest first, so the first few runs fill the memory and later runs read only what's new.

DISTRICT_PAGES = Path(__file__).resolve().parent.parent / "data" / "district_pages.json"
# Bump this whenever the rules for what counts as a show change (categories, filters): a page remembered as "not a show" under
# older rules is then read again once. Without it a show the rules newly accept (Samay Raina Live) stays hidden for good.
DISTRICT_RULES = 3
_MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()


def _district_over(slug, today):
    """True if the page's own name says the show has passed ("...-oct23-2026-buy-tickets", or a 2025 show)."""
    m = re.search(r"-(%s)(\d{1,2})-(20\d\d)-buy-tickets$" % "|".join(_MONTHS), slug)
    if m:
        try:
            return date(int(m.group(3)), _MONTHS.index(m.group(1)) + 1, int(m.group(2))) < today
        except ValueError:
            return False
    return bool(re.search(r"-20(1\d|2[0-5])(-|$)", slug.replace("-buy-tickets", "")))


def _description_category(text):
    """For a title that says nothing ("Samay Raina Live"): a few clear words in the opening of the description. Kept narrow on purpose:
    a description that merely mentions "sports" or "play" once put a water park among the shows."""
    t = (text or "")[:500].lower()
    if re.search(r"\b(stand-?up|stand up|comedian|comedians|comedy show|comedy night)\b", t):
        return "comedy"
    if re.search(r"\b(live in concert|live concert|in concert|live music|concert)\b", t):
        return "music"
    return None


def _show_kind(title, description, loose=False):
    """The kind of show from its title, else its description. A title that says "... Live" ("Satinder Sartaaj Live in Delhi",
    "Vivek Samtani Live") is a show: the description then only has to say which kind (laughter, or music). Titles with no
    "live" need the narrower rule above, since water parks and classes describe themselves as fun too."""
    kind = guess_category(title) or _description_category(description)
    live = re.search(r"\blive\b", title or "", re.I)
    if kind or not (loose or live):
        return kind
    t = (description or "")[:600].lower()
    if live and re.search(r"\b(laugh|laughs|laughter|comic|comedians?|humou?r|stand-?up|roast)\b", t):
        return "comedy"
    if not live and re.search(r"\b(comedians?|comic|stand-?up|comedy)\b", t):  # a well-known act's page: no "laughter" (an arcade has that too)
        return "comedy"
    words = r"music|musical|singing|singer|songs?|concert|band|dj|sufi|bhangra|ghazal|qawwali|melod\w+" if live else r"singer|singing|songs?|melod\w+|band|dj|sufi|bhangra|ghazal|qawwali|concert|tour"
    if re.search(r"\b(" + words + r")\b", t):
        return "music"
    return None


def _district_title(name, city):
    """"A R Rahman | Wonderment Tour Live in Concert | Mumbai" -> "A R Rahman – Wonderment Tour Live in Concert"."""
    parts = [p.strip() for p in re.split(r"\s+\|\s+", name or "") if p.strip()]
    if len(parts) > 1 and city and parts[-1].lower() == city.lower():
        parts = parts[:-1]
    return " – ".join(parts)


def parse_district_sitemap(html, page_url, src, entry):
    try:
        memory = json.loads(DISTRICT_PAGES.read_text())
    except (OSError, ValueError):
        memory = {}
    today = date.today()
    pages = re.findall(r"<url>\s*<loc>(.*?)</loc>(?:\s*<lastmod>(.*?)</lastmod>)?", html, re.S)
    todo = []
    for url, changed in pages:
        if not url.endswith("-buy-tickets") or url in _district_listed or _district_over(url.rsplit("/", 1)[-1], today):
            continue
        seen = memory.get(url)
        if seen is None or (seen["m"] != changed and seen["e"]) or (not seen["e"] and seen.get("v", 1) < DISTRICT_RULES):
            todo.append((changed, url))  # new, or a show whose page has changed, or "not a show" under older rules
    watch = [w.lower() for w in src.get("watch", [])]
    todo.sort(key=lambda t: t[0], reverse=True)  # newest first
    todo.sort(key=lambda t: 0 if any(w in t[1] for w in watch) else 1)  # then (the sort is stable) well-known acts first
    limit = int(os.environ.get("SITEMAP_MAX_PAGES") or src.get("max_pages", 600))
    print(f"      {len(pages)} pages in the sitemap, {len(todo)} to read" + (f", reading the first {limit}" if len(todo) > limit else ""))
    COVERAGE["District"] = {"listed": len(pages), "unread": max(0, len(todo) - limit),
                            "watched_unread": sum(1 for _, u in todo[limit:] if any(w in u for w in watch))}
    for changed, url in todo[:limit]:
        page = get_html(url, delay=src.get("crawl_delay", 0))
        if not page:
            continue  # not remembered, so the next run tries again
        nodes = extract_jsonld_events(page)
        for node in nodes:
            loc = node.get("location") if isinstance(node.get("location"), dict) else {}
            addr = loc.get("address")
            addr = ", ".join(str(addr.get(k) or "") for k in ("streetAddress", "addressLocality")) if isinstance(addr, dict) else str(addr or "")
            node["name"] = _district_title(node.get("name"), detect_city(f"{loc.get('name', '')}, {addr}"))
        # The kind of show comes from its title ("Concert", "Tour", "Comedy"...): a description mentions "play" or "run" for
        # almost anything, and this source also lists water parks and classes. A title that says nothing is left out; the
        # listing pages cover ordinary shows. No city is passed in: each show is filed under the city its own venue and
        # address name, and one that names none is left out.
        # a well-known act's page (its name is in the address) needs only the description to say music or laughter, not "Live" in the title
        kind = lambda n: _show_kind(n["name"], n.get("description"), loose=any(w in url for w in watch))  # noqa: E731
        near = lambda n: nearest_city(*(((n.get("location") or {}).get("geo") or {}).get(k) for k in ("latitude", "longitude"))) if isinstance(n.get("location"), dict) else None  # noqa: E731
        shows = [e for e in (jsonld_to_event(n, src["name"], near(n), kind(n), url) if kind(n) else None
                             for n in nodes) if e and e["city"] != "Unknown"]
        for e in shows:  # "Satinder Sartaaj Live in Jalandhar": the title's city beats an address that also names the highway to Delhi
            named = re.search(r"\blive in ([A-Za-z .]+?)\s*$", e["title"], re.I)
            e["city"] = (named and detect_city(named.group(1))) or e["city"]
        if not nodes:  # some pages carry no structured data: fall back to the page's own title and date
            fallback = meta_event(page, src["name"], None, None, url)
            if fallback and guess_category(fallback["title"]) and fallback["city"] != "Unknown":
                shows = [{**fallback, "category": guess_category(fallback["title"])}]
        memory[url] = {"m": changed, "e": shows, "v": DISTRICT_RULES}
    listed = {u for u, _ in pages}
    memory = {u: v for u, v in memory.items() if u in listed}  # pages District has dropped are forgotten
    try:
        DISTRICT_PAGES.write_text(json.dumps(memory, ensure_ascii=False, separators=(",", ":")))
    except OSError as exc:
        print(f"      ! couldn't save {DISTRICT_PAGES.name}: {exc}")
    return [e for u, v in memory.items() if u not in _district_listed for e in v["e"] if e["date"] >= today.isoformat()]


# ---------------------------------------------------------------- bookmyshow.com: every event in its sitemap
#
# BookMyShow's city pages show only some of what's on: its own sitemap lists 5,000+ event pages (only current ones; the
# listing pages gave us about 60 of the music and comedy ones). This reads the sitemap's concert-like pages one by one
# (BookMyShow's robots.txt asks for 10 seconds between requests, so it's slow), the pages of well-known acts first
# (`watch:` in sources.yaml), skipping pages the city pages already returned. Pages read are remembered in
# data/bms_pages.json; a show's page is read again after 10 days, a page that wasn't a show never. At most `max_pages` are
# read per run (the `SITEMAP_MAX_PAGES` environment variable overrides it, for a big first fill).

# Kept outside the repository's working tree when GNS_BMS_PAGES says so (the Mac's collect-local.sh does): the collector resets and
# cleans its clone at the start of every run, and a file that isn't committed was lost each time, so the same 100 pages were
# read again and again.
BMS_PAGES = Path(os.environ.get("GNS_BMS_PAGES") or Path(__file__).resolve().parent.parent / "data" / "bms_pages.json")
BMS_RULES = 3  # bump when the rules for what counts as a show change (see DISTRICT_RULES)
BMS_CONCERTY = re.compile(r"(tour|concert|live|festival|fest\b|unplugged|symphony|orchestra|world|india|night|jam\b|dj|band|music|sufi|"
                          r"ghazal|qawwali|opera|comedy|stand-?up|roast|singh|rahman|rehman|ghoshal|dosanjh|kumar|sharma|khan|"
                          r"gig|rock|jazz|indie|folk|bhajan|kirtan|mushaira|musical|karaoke|open-mic)")


def _node_category(node, title):
    kind = str(node.get("@type") or "")
    for key, cat in (("Comedy", "comedy"), ("Music", "music"), ("Theat", "theatre"), ("Sport", "sports")):
        if key in kind:
            return cat
    return _show_kind(title, node.get("description"))


def parse_bms_sitemap(html, page_url, src, entry):
    try:
        memory = json.loads(BMS_PAGES.read_text())
    except (OSError, ValueError):
        memory = {}
    today = date.today()
    others = set(_returned)  # pages the city listings already returned this run
    if "<loc>" not in (html or ""):
        # The index itself didn't load (the 3 Dec 07:00 run through the proxy got nothing back): read nothing new, change
        # nothing remembered, and still return the shows already known, so they don't drop out of this run.
        print("      the page index didn't load; using the shows already remembered")
        return [{**e, "url": u} for u, v in memory.items() if _page_id(u) not in others
                for e in v["e"] if e["date"] >= today.isoformat()]
    watch = [w.lower() for w in src.get("watch", [])]
    todo = []
    for url in re.findall(r"<loc>\s*(.*?)\s*</loc>", html):
        m = re.search(r"/events/([^/]+)/(et[0-9a-z]+)/?$", url, re.I)  # ids come in both cases: ET00515069 and et5g31o909
        if not m or _page_id(url) in others or not BMS_CONCERTY.search(m.group(1)):
            continue
        seen = memory.get(url)
        stale = seen and ((seen["e"] and (today - date.fromisoformat(seen["t"])).days >= 10) or (not seen["e"] and seen.get("v", 1) < BMS_RULES))
        if seen is None or stale:
            todo.append((0 if any(w in m.group(1) for w in watch) else 1, 0 if seen is None else 1, url))
    todo.sort()
    limit = int(os.environ.get("SITEMAP_MAX_PAGES") or src.get("max_pages", 40))
    print(f"      {len(todo)} concert-like pages to read" + (f", reading the first {limit}" if len(todo) > limit else ""))
    COVERAGE["BookMyShow"] = {"listed": len(re.findall(r"<loc>", html)), "unread": max(0, len(todo) - limit),
                              "watched_unread": sum(1 for k, _, _ in todo[limit:] if k == 0)}
    read = failed = 0
    for _, _, url in todo[:limit]:
        page = get_html(url, src.get("render_details", True), src.get("wait_ms", 3000), scroll=False, delay=src.get("crawl_delay", 10), lean=True)
        if not page:
            failed += 1
            continue  # not remembered, so the next run tries again
        read += 1
        nodes = extract_jsonld_events(page)
        shows = [e for e in (jsonld_to_event(n, src["name"], None, _node_category(n, n.get("name") or ""), url) if _node_category(n, n.get("name") or "") else None
                             for n in nodes) if e and e["city"] != "Unknown"]
        memory[url] = {"t": today.isoformat(), "e": shows, "v": BMS_RULES}
    listed = set(re.findall(r"<loc>\s*(.*?)\s*</loc>", html))
    print(f"      read {read} pages, {failed} failed; {len(memory)} remembered in {BMS_PAGES}")
    memory = {u: v for u, v in memory.items() if u in listed}  # pages BookMyShow has dropped are forgotten
    try:
        BMS_PAGES.write_text(json.dumps(memory, ensure_ascii=False, separators=(",", ":")))
    except OSError as exc:
        print(f"      ! couldn't save {BMS_PAGES.name}: {exc}")
    # A city's page for a multi-city tour (Aditya Rikhari's Mumbai, Kolkata and Bengaluru dates) names the tour's general page as its own
    # `url`, and that general page is usually already on the site from a city list. Matching on that url dropped the other cities' shows
    # as "already covered". So: skip a page only when the PAGE itself (not what it points to) came up in a list, and send people to the page.
    out = []
    for page_url, v in memory.items():
        if _page_id(page_url) in others:
            continue
        out.extend({**e, "url": page_url} for e in v["e"] if e["date"] >= today.isoformat())
    return out


# ---------------------------------------------------------------- ncpamumbai.com

_ncpa_listed = set()  # event pages the home-page reader returned this run
NCPA_GENRES = {
    "theatre": "theatre",
    "indian music": "music",
    "international music": "music",
    "western classical": "music",
    "western classical music": "music",
}


def parse_ncpa(html, page_url, src, entry):
    """
    Home page lists events under genre headings. Walk the document in order,
    remembering the last genre heading, date text and image, and emit an
    event each time we reach an /event/ link with a title.
    """
    soup = BeautifulSoup(html, "lxml")
    out, seen = [], set()
    genre, last_date, last_img, pending_title = None, None, None, None
    for el in soup.find_all(True):
        if el.name in ("h1", "h2", "h3", "h4", "h5") and not el.find("a"):
            txt = el.get_text(" ", strip=True).lower()
            if txt and txt not in NCPA_GENRES and txt not in ("dance", "films & screenings", "film & screenings",
                                                              "multi arts", "photography", "featured event",
                                                              "streaming now", "upcoming this week", "about us",
                                                              "in the news"):
                pending_title = el.get_text(" ", strip=True)  # featured cards: title in a heading, link says "View Event"
                continue
            if txt in NCPA_GENRES or txt in ("dance", "films & screenings", "film & screenings",
                                             "multi arts", "photography", "featured event"):
                genre = NCPA_GENRES.get(txt) if txt != "featured event" else genre
                if txt not in NCPA_GENRES and txt != "featured event":
                    genre = "skip"
            continue
        if el.name == "img" and el.get("src"):
            last_img = el["src"]
            continue
        if el.name == "a" and "/genre/" in (el.get("href") or ""):
            g = el.get_text(" ", strip=True).lower()
            genre = NCPA_GENRES.get(g, "skip")
            continue
        if el.name in ("span", "p", "div", "li", "time") and not el.find(True):
            txt = el.get_text(" ", strip=True)
            if re.fullmatch(r"\d{1,2} [A-Z][a-z]+ 20\d{2}", txt):
                last_date = txt
            continue
        if el.name == "a" and "/event/" in (el.get("href") or ""):
            title = el.get_text(" ", strip=True)
            href = el["href"]
            if (not title or title.lower().startswith(("view", "book"))) and pending_title:
                title = pending_title
            pending_title = None
            if not title or title.lower().startswith(("view", "book")) or href in seen or not last_date:
                continue
            seen.add(href)
            _ncpa_listed.add(href.rstrip("/").lower())
            day, _ = parse_date(last_date)
            category = None if genre in (None, "skip") else genre
            if genre == "skip":
                # dance / film / photography: only keep if the title clearly fits a tab
                category = None
                if not any(k in title.lower() for k in ("live", "comedy", "play", "concert", "jazz")):
                    continue
            ev = event(title, day, src["name"], entry.get("city"), category,
                       "NCPA", "", None, href, last_img, default=src.get("default_category"))
            if ev:
                out.append(ev)
    return out


# NCPA's home page lists only part of its calendar (a harmonium recital, a ghazal evening and a play were all missing).
# Its sitemaps list every event page with the date it last changed; this reads the pages changed in the last 90 days.
# An event page says "Venue <hall> Date Time 22 November 2026 | 10:30 am-12:30 pm ... Non Member Price Rs. 500".

# NCPA also runs talks, screenings, classes and exhibitions; these aren't shows.
_NCPA_NOT_SHOWS = re.compile(r"movies? under the stars|illustrated talks?|literature live|listening sessions?|page to stage|masterclass|"
                             r"demystifying|short film|reality check|screening|lecture|in conversation|\btalks?\b|workshop|"
                             r"connections india|photograph|exhibition|guided|orientation", re.I)
_NCPA_DATE = re.compile(r"(\d{1,2} [A-Z][a-z]+ 20\d\d)\s*\|\s*(\d{1,2}(?::\d{2})?\s*[ap]m)", re.I)


def parse_ncpa_sitemap(html, page_url, src, entry):
    today = date.today()
    cutoff = (today.toordinal() - 90)
    out = []
    for url, changed in re.findall(r"<url>\s*<loc>(.*?)</loc>(?:\s*<lastmod>(.*?)</lastmod>)?", html, re.S):
        if "/event/" not in url or not changed or date.fromisoformat(changed[:10]).toordinal() < cutoff:
            continue
        if url.rstrip("/").lower() in _ncpa_listed:
            continue
        page = get_html(url, delay=src.get("crawl_delay", 0.5))
        if not page:
            continue
        soup = BeautifulSoup(page, "lxml")
        title = re.sub(r"\s*[-–|]\s*NCPA\s*$", "", soup.title.get_text(" ", strip=True) if soup.title else "").strip()
        text = re.sub(r"\s+", " ", soup.get_text(" ", strip=True))
        m = re.search(r"Venue (.+?) Date Time", text)
        hall = m.group(1).strip() if m else ""
        details = text.split("Event Details", 1)[1][:300] if "Event Details" in text else ""
        category = guess_category(title) or guess_category(f"{title} {details}")
        if category not in ("music", "theatre", "comedy") or _NCPA_NOT_SHOWS.search(title):
            continue  # talks, masterclasses, screenings and exhibitions are left out
        prices = [int(x.replace(",", "")) for x in re.findall(r"Price Rs\. ?([\d,]+)", text)]
        og = soup.find("meta", property="og:image")
        for day_text, time_text in dict.fromkeys(_NCPA_DATE.findall(text)):  # the page repeats its dates
            day, hhmm = parse_date(f"{day_text}, {time_text.upper()}")
            ev = event(title, day, src["name"], "Mumbai", category, "NCPA", hhmm, min(prices) if prices else None, url,
                       og["content"] if og and og.get("content") else None, hint=details, place=f"NCPA, {hall}, Mumbai")
            if ev and ev["date"] >= today.isoformat():
                out.append(ev)
    return out


# ---------------------------------------------------------------- prithvitheatre.org

# Plays (event type PL) are theatre; of Prithvi's other listings, these are shows. Talks
# and film screenings are left out.
PRITHVI_KINDS = {"Music Shows": "music", "Concerts": "music", "Performances": "theatre"}
PRITHVI_BOOKING = "https://prithvitheatre.org/booktickets"


def parse_prithvi(html, page_url, src, entry):
    """
    Prithvi's site reads its whole schedule from one JSON feed: shows (aEV) and the days each is on (aSI). Since the site
    was rebuilt in late 2026 the feed carries no times or prices (their own schedule page shows none either); each show
    links to its BookMyShow page, which has them. The earlier layout (performances in aST, stages in aVN) is still read.
    """
    data = json.loads(html)["BookMyShow"]
    shows = {e["EventCode"]: e for e in data.get("aEV", [])}
    stages = {v["Venue_strID"]: v["Venue_strName"] for v in data.get("aVN", [])}
    out = []
    for perf in data.get("aST") or data.get("aSI") or []:
        e = shows.get(perf["EventCode"])
        if not e:
            continue
        genres = [g.strip() for g in (e.get("Genre") or "").split(",")]
        if "Films" in genres:
            continue  # NTLive screenings are films, not live shows
        cat = ("theatre" if e.get("EventType") == "PL" or {"Theatre", "Drama"} & set(genres)
               else next((PRITHVI_KINDS[g] for g in genres if g in PRITHVI_KINDS), None))
        if not cat:
            continue
        d, t = perf.get("ShowDateCode", ""), perf.get("ShowTimeNumeric", "")
        if not re.fullmatch(r"\d{8}", d):
            continue
        price = int(float(e.get("MinPrice") or 0)) or None  # 0 = free
        about = summary(e.get("Synopsis"))
        ev = event(e["EventTitle"], f"{d[:4]}-{d[4:6]}-{d[6:]}", src["name"], entry.get("city"), cat,
                   perf.get("ScreenName") or "Prithvi Theatre", f"{t[:2]}:{t[2:]}" if re.fullmatch(r"\d{4}", t) else "",
                   price, e.get("Event_strUrlMapping") or PRITHVI_BOOKING,
                   f"https://in.bmscdn.com/Events/moviecard/{e['ImageCode']}.jpg" if e.get("ImageCode") else None,
                   hint=f"{about} {e.get('Genre', '')}", place=stages.get(perf.get("VenueID"), "Juhu, Mumbai"),
                   about=about, lang=language(cat, e.get("strLanguage", "")))  # the site states it: "Hindi", "English/Hindi"
        if ev:
            out.append(ev)
    return out


# ---------------------------------------------------------------- thepianoman.in

_pianoman_pages = {}  # show page -> (description, price)


def _pianoman_details(href, src):
    """A show's own page adds what the list lacks: its description and ticket price."""
    if href not in _pianoman_pages:
        html = get_html(href, delay=src.get("crawl_delay", 0))
        about, price = "", None
        if html:
            soup = BeautifulSoup(html, "lxml")
            desc = soup.select_one("div.content")
            about = desc.get_text(" ", strip=True) if desc else ""
            m = re.search(r"₹\s*([\d,]+)", soup.get_text(" "))
            price = int(m.group(1).replace(",", "")) if m else None
        _pianoman_pages[href] = (about, price)
    return _pianoman_pages[href]


def parse_pianoman(html, page_url, src, entry):
    """
    One venue's list: a card per show with its title, date (29.09.26), seating time,
    the club's genre label (Jazz, Sufi, Retro…) and the venue's logo, named in its alt text.
    """
    soup = BeautifulSoup(html, "lxml")
    out = []
    for card in soup.select("div.card-body"):
        title, link = card.select_one(".cs-title"), card.select_one("a[href*='/event/detail/']")
        when = card.select_one(".cs-venue-date")
        m = when and re.search(r"(\d{2})\.(\d{2})\.(\d{2})", when.get_text())
        if not (title and link and m):
            continue
        seating = card.select_one(".cs-venue-time")
        tm = seating and re.search(r"\d{1,2}:\d{2}\s*[AP]M", seating.get_text(), re.I)
        time = datetime.strptime(tm.group(0).replace(" ", "").upper(), "%I:%M%p").strftime("%H:%M") if tm else ""
        label = next((d.get_text(" ", strip=True) for d in card.select("div.cs-text") if "cs-venue-date" not in d["class"]), "")
        logo, img = card.select_one(".cs-logo img"), card.select_one(".card-img img")
        name = title.get_text(" ", strip=True)
        about, price = _pianoman_details(link["href"], src)
        ev = event(name, f"20{m[3]}-{m[2]}-{m[1]}", src["name"], entry.get("city"),
                   "comedy" if re.search(r"\b(comedy|stand-?up)\b", name, re.I) else "music",
                   logo.get("alt", "The Piano Man") if logo else "The Piano Man", time, price, link["href"],
                   img.get("src") if img else None, hint=f"{label} {about}", about=about)
        if ev:
            out.append(ev)
    return out


# ---------- Khar Comedy Club (kharcomedyclub.com) ----------
# The club's own site draws its show list from a published Google Sheet named in its config.js
# ("Show list live from Google Sheet", in the site's footer). We read the same sheet and keep only what the site
# itself shows: rows marked "On website: Yes", minus the titles config.js hides, minus workshops and wellness classes.
KCC_SITE = "https://www.kharcomedyclub.com"
KCC_VENUES = {"KCC": "Khar Comedy Club", "Loft52": "Loft52, Khar Comedy Club"}
KCC_SKIP_TYPES = re.compile(r"workshop|wellness|yoga|class", re.I)
KCC_DAYS = {"mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6}
KCC_REPEAT_DAYS = 14  # weekly shows ("Every Thu, Fri, Sat, Sun") are listed for the next two weeks


def kcc_config(js):
    """(sheet csv url, hidden title words, {tour show name: (city, venue)}) from the site's config.js."""
    m = re.search(r"csv\s*:\s*[\"']([^\"']+output=csv[^\"']*)", js)
    hide = re.search(r"KCC_HIDE_TITLES\s*=\s*(\[[^\]]*\])", js)
    try:
        words = [w.lower() for w in json.loads(hide.group(1))] if hide else []
    except ValueError:
        words = []
    stops = {name.strip(): (city, venue) for city, venue, name in
             re.findall(r'"city"\s*:\s*"([^"]+)"\s*,\s*"venue"\s*:\s*"([^"]+)"\s*,\s*"show"\s*:\s*"([^"]+)"', js)}
    return (m.group(1) if m else None), words, stops


def kcc_times(text):
    """'8:00 PM' / '6:00 PM & 8:00 PM' / '18:00:00 PM, 8:00 PM' -> ['18:00', '20:00']"""
    out = []
    for h, mi, ap in re.findall(r"(\d{1,2}):(\d{2})(?::\d{2})?\s*([AP]M)?", text or "", re.I):
        h = int(h)
        if ap and h <= 12:
            h = h % 12 + (12 if ap.upper() == "PM" else 0)
        if h < 24:
            out.append(f"{h:02d}:{mi}")
    return list(dict.fromkeys(out))


def kcc_price(tiers, fallback=None):
    """'Early Bird:499:0 | Regular:799:10 | Last phase:999:0' -> the cheapest tier still on sale (count not 0), else the cheapest."""
    parsed = []
    for part in (tiers or "").split("|"):
        bits = [b.strip() for b in part.split(":")]
        if len(bits) >= 2 and re.fullmatch(r"\d+", bits[1]):
            parsed.append((int(bits[1]), bits[2] if len(bits) > 2 else ""))
    live = [p for p, left in parsed if left != "0"]
    return min(live) if live else (min(p for p, _ in parsed) if parsed else fallback)


def kcc_dates(row, today):
    """A row's dates: its own date, or for a weekly show the matching days in the next KCC_REPEAT_DAYS days."""
    when = (row.get("Date") or "").strip()
    if when:
        try:
            return [datetime.strptime(when, "%d %b %Y").date().isoformat()]
        except ValueError:
            return []
    days = {KCC_DAYS[d[:3].lower()] for d in re.findall(r"[A-Za-z]{3,}", row.get("Repeats") or "") if d[:3].lower() in KCC_DAYS}
    skip = set(re.findall(r"\d{1,2} [A-Za-z]{3} \d{4}", row.get("Skip dates") or ""))
    skip = {datetime.strptime(x, "%d %b %Y").date().isoformat() for x in skip}
    out = []
    for i in range(KCC_REPEAT_DAYS):
        d = today + timedelta(days=i)
        if d.weekday() in days and d.isoformat() not in skip:
            out.append(d.isoformat())
    return out


def kcc_rows(text):
    """The sheet's rows as dicts: its first line is a banner of column groups, the second the column names."""
    rows = list(csv.reader(io.StringIO(text)))
    head = next((i for i, r in enumerate(rows[:5]) if "Show name" in r), None)
    if head is None:
        return []
    names = [h.strip() for h in rows[head]]
    return [{n: (r[i].strip() if i < len(r) else "") for i, n in enumerate(names)} for r in rows[head + 1:]]


def parse_kcc(js, page_url, src, entry, today=None, sheet=None):
    today = today or date.today()
    csv_url, hidden, stops = kcc_config(js)
    text = sheet if sheet is not None else (fetch(csv_url) if csv_url else None)
    if not text:
        return []
    out = []
    for row in kcc_rows(text):
        name = re.sub(r"\s+", " ", row.get("Show name", "")).strip()
        if row.get("On website") != "Yes" or not name or any(w in name.lower() for w in hidden):
            continue
        if KCC_SKIP_TYPES.search(f"{row.get('Event type', '')} {row.get('Category', '')}"):
            continue
        city, place = "Mumbai", "Khar West, Mumbai"
        venue = KCC_VENUES.get(row.get("Venue", "").strip())
        if not venue:  # a stop of a tour the club runs in another city: "Sumit Sourav (The Manifest Tour) · Delhi"
            stop = stops.get(name)
            if not stop:
                continue
            city, venue = stop[0], re.split(r"\s+[|&]\s+", stop[1])[0]
            place = f"{venue}, {city}"
            name = re.sub(r"\s+·\s+[^·]+$", "", name)
        lineup = re.sub(r"\s+", " ", row.get("Line-up", "")).strip()
        title = name if (not lineup or lineup.lower() in name.lower() or re.search(r"various|surprise|new material", lineup, re.I)) else f"{name} ft. {lineup}"
        times = kcc_times(row.get("Time")) or [""]
        poster = row.get("Poster", "")
        image = f"{KCC_SITE}/posters/{poster}" if poster and not poster.startswith("http") else None
        link = (f"{KCC_SITE}/#/booking" if row.get("KCC tickets") == "On" else "") or row.get("District link") or row.get("BookMyShow link") or KCC_SITE
        about = row.get("About", "")
        hint = f"{row.get('Category', '')} {row.get('Event type', '')} {about}"
        cat = ("theatre" if re.search(r"mentalist|magic", hint, re.I) else
               "comedy" if re.search(r"comedy|stand-?up|improv|duos|solos|gala|alternate|riff|pop-up|exclusive|podcast|panel", hint, re.I) else None)
        lang = row.get("Language", "").strip().lower()
        for day in kcc_dates(row, today):
            if day < today.isoformat():
                continue
            for time in times:
                ev = event(title, day, src["name"], city, cat, venue, time, kcc_price(row.get("Ticket prices (auto)")), link,
                           image, hint=hint, default="comedy", place=place, about=about or None, lang=[lang] if lang else None)
                if ev:
                    if len(times) > 1:  # two shows the same night: one entry each
                        ev["id"] = make_id(f"{name} {time}", day, venue)
                    out.append(ev)
    return out

# ---------------------------------------------------------------- G5A Warehouse (Mumbai)
# A WordPress site on the Modern Events Calendar plugin. /calendar/ links every upcoming date of every programme as
# /calendar/<slug>/?occurrence=YYYY-MM-DD, and each of those pages carries a schema.org Event. Its quirks: every Event
# says price "0" (paid passes too, sold on checkout.g5a.org), and the place is "G5A Foundation ... - Official".

G5A_VENUE = {"name": "G5A Warehouse", "address": "Laxmi Mills Estate, Shakti Mills Lane, Mahalaxmi, Mumbai"}
G5A_OCCURRENCE = re.compile(r"/calendar/[^/?#]+/\?occurrence=(\d{4}-\d{2}-\d{2})$")
G5A_CATEGORY = {"theatre": "theatre", "music": "music", "comedy": "comedy", "stand-up": "comedy", "dance": "theatre",
                "performance": "theatre", "performances": "theatre"}
G5A_SKIP = re.compile(r"\b(cinema|film|screening|talk|conversation|panel|rehearsal|workshop|residency open studio|"
                      r"language arts|book launch|reading)\b", re.I)
# When the programme's own categories don't say (no category, "in residence", "Interdisciplinary"), the show's own
# name and blurb do: a dance evening, a jazz collective's premiere, a touring performing-arts piece.
G5A_WORDS = [(re.compile(r"\b(stand-?up|comedy|comic)\b", re.I), "comedy"),
             (re.compile(r"\b(jazz|concert|band|orchestra|quartet|trio|gig|songs?|musicians?|live music|album)\b", re.I), "music"),
             (re.compile(r"\b(dance|dancers?|choreograph\w*|play|theatre|theater|performing arts|staged|actors?)\b", re.I), "theatre")]


def g5a_category(html):
    """Our category from the programme's own event categories (Theatre, Music, Cinema House ...), or else from the
    show's name and blurb; None = not a show we list (films, talks, workshops, readings)."""
    soup = BeautifulSoup(html, "lxml")
    cats = [a.get_text(" ", strip=True).lower() for a in soup.select('a[href*="/event-category/"]')]
    if any(G5A_SKIP.search(c) for c in cats):
        return None
    for c in cats:
        for word, cat in G5A_CATEGORY.items():
            if re.search(rf"\b{re.escape(word)}\b", c):
                return cat
    for node in extract_jsonld_events(html):
        text = f"{node.get('name') or ''} {node.get('description') or ''}"
        if G5A_SKIP.search(node.get("name") or ""):
            return None
        for pattern, cat in G5A_WORDS:
            if pattern.search(text):
                return cat
    return None


def parse_g5a(html, page_url, src, entry, today=None, pages=None):
    """`pages`: url -> html, for tests (otherwise each show page is fetched)."""
    today = today or date.today()
    links = []
    for a in BeautifulSoup(html, "lxml").find_all("a", href=True):
        href = a["href"].strip()
        m = G5A_OCCURRENCE.search(href)
        if m and m.group(1) >= today.isoformat() and href not in links:
            links.append(href)
    print(f"      {len(links)} upcoming dates listed")
    out = []
    for link in links[: src.get("max_pages", 60)]:
        page = pages.get(link) if pages is not None else get_html(link, delay=src.get("crawl_delay", 0))
        if not page:
            continue
        cat = g5a_category(page)
        if not cat:
            continue  # film screenings, talks and workshops: the site lists live shows only
        for node in extract_jsonld_events(page):
            if G5A_SKIP.search(node.get("name") or ""):
                continue
            node = dict(node, location=dict(G5A_VENUE, **{"@type": "Place"}))
            offers = node.get("offers")
            if isinstance(offers, dict) and str(offers.get("price")) in ("0", "0.0", ""):
                node["offers"] = {k: v for k, v in offers.items() if k != "price"}  # "0" means "not filled in", not free
            ev = jsonld_to_event(node, src["name"], "Mumbai", cat, link)
            if ev:
                out.append(ev)
    return out


PARSERS = {
    "jsonld": parse_jsonld,
    "detail_pages": parse_detail_pages,
    "district": parse_district,
    "district_sitemap": parse_district_sitemap,
    "bms_sitemap": parse_bms_sitemap,
    "ncpa_sitemap": parse_ncpa_sitemap,
    "ncpa": parse_ncpa,
    "prithvi": parse_prithvi,
    "pianoman": parse_pianoman,
    "kcc": parse_kcc,
    "g5a": parse_g5a,
}
