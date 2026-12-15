"""
Shared scraping utilities.

Two ways to get a page:
  fetch(url)            plain HTTP, fast, works for server-rendered sites
  render(url)           headless Chromium via Playwright, for pages that only
                        fill in with JavaScript

Two generic ways to read events out of a page:
  extract_jsonld_events schema.org Event objects embedded for search engines
  meta_event            og:title / description fallback for detail pages
"""

import atexit
import html
import hashlib
import json
import re
import time
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup
from dateutil import parser as dateparser

from .cities import CITIES, detect_city
from .genres import language, tag as tag_genres

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/126.0 Safari/537.36"
    ),
    "Accept-Language": "en-IN,en;q=0.9",
}

CATEGORIES = ("music", "theatre", "sports", "comedy")

# Classes and craft sessions some platforms list alongside shows (thumpN files them all as music).
NOT_SHOWS = re.compile(
    r"\b(workshop|workshops|masterclass|pottery|painting|art date|block printing|clay|candle making|resin art|"
    r"crochet|embroidery|terrarium|baking class|cooking class|sip and paint|paint and sip|craft|"
    r"ikebana|tote bag|texture art|shan shui|kids art|art party|resin galaxy|paint your tote)\b"
    # Activities and attractions that District and BookMyShow list beside shows (a kids' play area is not a play).
    r"|(?:play|jump|fun|soft ?play|kids?|kidz|indoor) (?:area|zone|park|land|centre|center|garden|place)s?\b|\bkids? play\b|\bplay ?(?:n|'n'|and) ?learn\b|"
    r"\bindoor (?:rock )?climbing\b|\bgo-?kart(?:ing)?\b|\bkarting\b|\bshooting (?:range|academy|sports|foundation)\b|\bair rifle\b|\blive shoot\b|"
    r"\bsailing\b|\byacht\b|\bmuseum\b|\bstadium tour\b|\btheme park\b|\bwater ?park\b|\bamusement\b|\btrampoline\b|\bescape room\b|"
    r"\blaser tag\b|\bcycling\b|\bcycle ride\b|\be-cycling\b|\bshort films?\b|\bfilm screening\b|\bmovie night\b|\bflea market\b|\bbrand expo\b|\bchristmas market\b"
    # Trade events, schools' own events, virtual challenges, clubs and accommodation packages.
    r"|\b(?:conference|expo|summit|montessori|inter-?school|business school)\b|\bschool (?:athletics|chess|sports|annual)\b|\bslide school\b|"
    r"\bvirtual (?:run|ride|marathon)\b|\brun clubs?\b|\bmeet-?ups?\b|\bboard ?games?\b|\bstay \+"
    # Art workshops, play dates and rage rooms that thumpN lists beside gigs.
    r"|\b(?:resin|tie dye|kintsugi|hirameki|sumi e|shell mirror|wax flower|cheriyal mask|drawing party|play ?date|rage (?:room|therapy)|talking to the moon|art your rock|institute of media)\b",
    re.I)

CATEGORY_KEYWORDS = {
    "comedy": ["comedy", "comic", "stand-up", "standup", "stand up", "improv", "open mic", "roast", "crowd work"],
    "theatre": ["theatre", "theater", "theatrical", "play", "drama", "musical", "natak", "monologue",
                "dastangoi", "storytelling",
                # dance is filed with theatre; the forms are named, since "dance" alone is as often a club night
                "ballet", "kathak", "bharatanatyam", "kuchipudi", "odissi", "mohiniyattam", "mohiniattam", "kathakali",
                "yakshagana", "contemporary dance", "dance company", "dance collaboration", "dance production",
                "dance performance", "dance drama", "dance recital", "puppetry"],
    "sports": ["cricket", "football", "ipl", "isl", "kabaddi", "match", "marathon",
               "tennis", "badminton", "hockey", "10k", "5k", "run", "race", "championship",
               "t20i", "t20", "odi", "test cricket", "world cup"],
    "music": ["concert", "live music", "gig", "gigs", "band", "tour", "dj", "festival", "garba", "dandiya", "dhandiya", "dandia", "raas", "raass", "navratri",
              "classical", "jazz", "indie", "rock", "hip hop", "sufi", "ghazal",
              "orchestra", "symphonic", "recital", "philharmonic", "qawwali", "unplugged", "jam", "jamming",
              # how NMACC and others describe a concert without saying "concert" (Aditya Gadhvi's "folk voices", Dec 2026)
              "singer", "singers", "vocals", "vocalist", "folk music", "folk songs", "folk voices", "folk singer", "carnatic",
              "hindustani", "raga", "ragas", "bhajan", "bhajans", "kirtan", "melodies", "album", "songs"],
}

# ---------------------------------------------------------------- fetching

# A source can be read through a proxy (sources.yaml `proxy:`): BookMyShow refuses cloud servers' own addresses, so on
# the AWS server it is read through rented Indian home-broadband addresses. run.py switches the proxy on for that
# source only; everything else goes direct. PROXY_BYTES adds up what went through it, since the proxy bills by data.
PROXY = None
PROXY_BYTES = 0
# Only what the page's event data needs goes through the proxy: no pictures, fonts, video or styling, and nothing
# from other sites (ads, analytics). Keeps the proxy bill to a fraction of a full page load.
PROXY_SKIP_TYPES = {"image", "media", "font", "stylesheet"}


def set_proxy(url):
    """Use this proxy (http://user:pass@host:port) for every request until set_proxy(None)."""
    global PROXY
    PROXY = url or None


def _proxy_allowed(request, keep_hosts, lean=False):
    """lean: the page's own HTML only, no scripts. BookMyShow writes its event data into the page itself, so a lean load
    is usually enough (about 235 KB of page against about 1.5 MB with its scripts)."""
    host = urlparse(request.url).hostname or ""
    if lean and request.resource_type != "document":
        return False
    return request.resource_type not in PROXY_SKIP_TYPES and any(h in host for h in keep_hosts)


def _has_event_data(html):
    return bool(html) and "application/ld+json" in html and '"@type"' in html


def fetch(url, timeout=25):
    """GET a page and return its HTML, or None on any failure."""
    global PROXY_BYTES
    try:
        proxies = {"http": PROXY, "https": PROXY} if PROXY else None
        r = requests.get(url, headers=HEADERS, timeout=timeout, proxies=proxies)
        if PROXY:
            PROXY_BYTES += len(r.content) + sum(len(k) + len(v) for k, v in r.headers.items())
        r.raise_for_status()
        if "charset" not in r.headers.get("content-type", "").lower():
            try:  # requests assumes Latin-1 when a page doesn't say (thumpN's "Bacardí" became "BacardÃ­"); these sites are UTF-8
                return r.content.decode("utf-8")
            except UnicodeDecodeError:
                pass
        return r.text
    except Exception as exc:  # noqa: BLE001
        print(f"  ! fetch failed {url}: {exc}")
        return None


# One browser for the whole run; launching Chromium per page was most of the run time. A proxied source gets a
# browser of its own, launched with that proxy, so no other source's pages ever go through it.
_playwright = None
_browsers = {}  # proxy URL ("" = direct) -> browser


def _proxy_settings(url):
    u = urlparse(url)
    out = {"server": f"{u.scheme or 'http'}://{u.hostname}:{u.port}" if u.port else f"{u.scheme or 'http'}://{u.hostname}"}
    if u.username:
        from urllib.parse import unquote
        out.update(username=unquote(u.username), password=unquote(u.password or ""))
    return out


def _get_browser():
    global _playwright
    key = PROXY or ""
    b = _browsers.get(key)
    if b is None or not b.is_connected():
        from playwright.sync_api import sync_playwright
        if _playwright is None:
            _playwright = sync_playwright().start()
            atexit.register(_close_browser)
        b = _playwright.chromium.launch(**({"proxy": _proxy_settings(PROXY)} if PROXY else {}))
        _browsers[key] = b
    return b


def _close_browser():
    for b in _browsers.values():
        try:
            if b.is_connected():
                b.close()
        except Exception:  # noqa: BLE001
            pass
    if _playwright is not None:
        _playwright.stop()


def reset_browser():
    """Throw away the current browser (and everything it remembers) so the next page starts from a clean slate."""
    b = _browsers.pop(PROXY or "", None)
    try:
        if b is not None and b.is_connected():
            b.close()
    except Exception:  # noqa: BLE001
        pass


def render(url, wait_ms=2500, scroll=True, lean=False):
    """Load a page in headless Chromium and return the rendered HTML.
    lean: a page read only for the event data written into it (an event's own page, or a listing whose shows are all in
    its JSON-LD). Through the proxy, such a page is loaded without its scripts first (a fraction of the data), and in
    full only if that lacks the event data. Other listing pages load in full: BookMyShow adds their shows with scripts
    as the page scrolls."""
    if PROXY and lean:
        html = _render(url, wait_ms, scroll, lean=True)
        if _has_event_data(html):
            return html
        print("      (no event data in the page itself; loading it with its scripts)")
    return _render(url, wait_ms, scroll)


def _render(url, wait_ms=2500, scroll=True, lean=False):
    try:
        import playwright  # noqa: F401
    except ImportError:
        print("  ! playwright not installed; run: pip install playwright && playwright install chromium")
        return None
    try:
        # A fresh context per page: no cookies or storage carry over from the previous page. BookMyShow returned a
        # stripped listing for every city after the first, which looks like it was reacting to the session it remembered.
        context = _get_browser().new_context(user_agent=HEADERS["User-Agent"])
        page = context.new_page()
        if PROXY:
            keep = (urlparse(url).hostname or "").split(".")[-2:-1] + ["bmscdn"]  # the site's own name (bookmyshow) and its script host
            page.route("**/*", lambda route: route.continue_() if _proxy_allowed(route.request, keep, lean) else route.abort())
            page.on("requestfinished", _count_proxy_bytes)
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=45000)
            page.wait_for_timeout(300 if lean else wait_ms)  # nothing to wait for when no scripts run
            if scroll and not lean:  # trigger lazy-loaded rows on listing pages: scroll to the end until nothing more appears
                height = 0
                for _ in range(10):
                    page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
                    page.wait_for_timeout(700)
                    now = page.evaluate("document.body.scrollHeight")
                    if now == height:
                        break
                    height = now
            return page.content()
        finally:
            context.close()
    except Exception as exc:  # noqa: BLE001
        print(f"  ! render failed {url}: {exc}")
        return None


def _count_proxy_bytes(request):
    global PROXY_BYTES
    try:
        sz = request.sizes()
        PROXY_BYTES += sz.get("responseBodySize", 0) + sz.get("responseHeadersSize", 0) + sz.get("requestHeadersSize", 0)
    except Exception:  # noqa: BLE001
        pass


_last_request = {}  # host -> time of our previous request to it


def get_html(url, use_render=False, wait_ms=2500, scroll=True, delay=0, lean=False):
    """`delay`: minimum seconds between requests to the same site (a source's robots.txt crawl-delay).
    `lean`: see render()."""
    host = urlparse(url).netloc
    wait = delay - (time.monotonic() - _last_request.get(host, -1e9))
    if wait > 0:
        time.sleep(wait)
    try:
        return render(url, wait_ms, scroll, lean) if use_render else fetch(url)
    finally:
        _last_request[host] = time.monotonic()


# ---------------------------------------------------------------- helpers

def guess_category(text, fallback=None):
    t = (text or "").lower()
    for cat, words in CATEGORY_KEYWORDS.items():
        if any(re.search(r"\b" + re.escape(w) + r"\b", t) for w in words):
            return cat
    return fallback


# Some sources file every concert under their "performances" (theatre) list; a title that plainly says concert, band, DJ or unplugged is music.
_STRONG_MUSIC = re.compile(r"\b(concert|unplugged|band|dj|jazz|sufi|ghazal|qawwali|orchestra|symphony|symphonic|philharmonic|live music|tribute|bhajans?|kirtan|live (?:in|at|from))\b", re.I)   # "<artist> Live in Mumbai" is how NMACC titles a band's show (Agam, Dec 2026)
_THEATRE_WORDS = re.compile(r"\b(play|drama|theatre|theater|natak|nataka|ramleela|ramlila|dance|monologue|dastangoi|storytelling|theatrical)\b", re.I)


def fix_category(e):
    """Correct a show filed under the wrong list (a concert in the theatre list). Changes e in place; returns it."""
    if e.get("category") == "theatre" and _STRONG_MUSIC.search(e.get("title", "")) and not _THEATRE_WORDS.search(e.get("title", "")):
        e["category"] = "music"
    return e


def make_id(title, day, venue):
    raw = f"{title}|{day}|{venue}".lower()
    raw = re.sub(r"[^a-z0-9|]", "", raw)
    return hashlib.sha1(raw.encode()).hexdigest()[:12]


def parse_date(text):
    """
    Turn 'Sat, 12 Dec, 7:00 PM', '6 September 2026', '2026-09-20T19:30'
    into (YYYY-MM-DD, HH:MM). Returns (None, '') if no day can be found.
    Dates without a year are assumed to be the next occurrence.
    """
    if not text:
        return None, ""
    text = text.strip()
    # Ranges like 'Sat, 12 Sep – Sun, 13 Sep, 7:00 PM' -> take the first day + any time.
    first = re.split(r"\s[–-]\s", text)[0]
    time_match = re.search(r"\d{1,2}:\d{2}\s*[AP]M", text, re.I)
    if time_match and time_match.group(0) not in first:
        first = f"{first}, {time_match.group(0)}"
    # Need an actual day: '12 Dec', 'Aug 25', or ISO. 'Late 2026' or 'November 2026' won't do.
    if not re.search(r"\d{1,2}\s*[A-Za-z]{3,}|[A-Za-z]{3,}\.?\s*\d{1,2}\b|\d{4}-\d{2}-\d{2}", first):
        return None, ""
    try:
        if re.match(r"\d{4}-\d{2}-\d{2}", first):
            # Year-month-day. The day-first rule below would read "2026-11-01" as 11 January, so any show whose day was
            # 12 or less landed on the wrong date (or in the past, and was dropped).
            try:
                dt = dateparser.isoparse(first)
            except ValueError:
                dt = dateparser.parse(first, yearfirst=True, dayfirst=False, fuzzy=True, default=datetime(date.today().year, 1, 1))
        else:
            dt = dateparser.parse(first, dayfirst=True, fuzzy=True, default=datetime(date.today().year, 1, 1))
    except (ValueError, OverflowError):
        return None, ""
    has_year = re.search(r"\b(20\d{2})\b", first) is not None
    if not has_year and dt.date() < date.today() - timedelta(days=7):
        dt = dt.replace(year=dt.year + 1)
    time_str = dt.strftime("%H:%M") if time_match or "T" in first else ""
    if dt.tzinfo is not None and dt.utcoffset() == timedelta(0) and re.search(r"(Z|[+-]00:?00)$", text):
        # A time in UTC (thumpN writes "2027-02-20T12:30:00Z"): show it as India time, which is 6 pm here, not 12:30
        if dt.hour == 0 and dt.minute == 0:
            time_str = ""  # midnight UTC means "no time given"
        else:
            dt = dt.astimezone(ZoneInfo("Asia/Kolkata"))
            time_str = dt.strftime("%H:%M")
    return dt.date().isoformat(), time_str


def summary(text, limit=420):
    """A show's description as short plain text for the dashboard's detail view."""
    text = re.sub(r"<[^>]+>", " ", html.unescape(text or ""))
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) <= limit:
        return text
    return text[:limit].rsplit(" ", 1)[0].rstrip(".,;:!-– ") + "…"


def tidy_title(title, city=None):
    """"A R Rahman | Wonderment Tour Live in Concert | Mumbai" -> "A R Rahman – Wonderment Tour Live in Concert": pipes read as dashes,
    a closing city name (the site's own, it's the page's city already) and stray asterisks go."""
    parts = [p.strip(" *_") for p in re.split(r"\s+\|\s+", title) if p.strip(" *_")]
    if len(parts) > 1 and city and parts[-1].lower() == city.lower():
        parts = parts[:-1]
    out = " – ".join(parts) if parts else title
    return re.sub(r"\s*[–-]\s*$", "", out).strip() or title


SELLERS = re.compile(r"bookmyshow|district|paytm|insider|zomato|ticketmaster|ticketgenie|townscript|allevents|meraevents|skillbox|thumpn|^tbd$|^n/?a$", re.I)
IST = timezone(timedelta(hours=5, minutes=30))


def ist_iso(text):
    """An ISO timestamp from a site (UTC 'Z' or with an offset) as local India time, 'YYYY-MM-DDTHH:MM'. '' if it isn't a full timestamp."""
    if not isinstance(text, str) or not re.match(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}", text.strip()):
        return ""
    try:
        dt = dateparser.isoparse(text.strip())
    except ValueError:
        return ""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=IST)
    return dt.astimezone(IST).strftime("%Y-%m-%dT%H:%M")


def real_organizer(value):
    """The organizer's name when the site names one: not a ticket seller, not a placeholder."""
    if isinstance(value, list):
        value = value[0] if value else None
    name = value.get("name") if isinstance(value, dict) else value
    name = re.sub(r"\s+", " ", name).strip() if isinstance(name, str) else ""
    return "" if len(name) < 3 or SELLERS.search(name) else name[:120]


def organizer_url(value):
    """The organizer's own web address when the site states one (never a ticket seller's page)."""
    if isinstance(value, list):
        value = value[0] if value else None
    url = value.get("url") or value.get("sameAs") if isinstance(value, dict) else ""
    url = url[0] if isinstance(url, list) and url else url
    url = url.strip() if isinstance(url, str) else ""
    return url[:300] if re.match(r"https?://[^\s/]+\.[^\s/]+", url) and not SELLERS.search(url) else ""


def event(title, day, source, city, category=None, venue="", time="", price=None, url="", image=None, hint="", default=None, place="", about=None, lang=None, extra=None):
    """
    Build a normalised event dict; returns None if it lacks a title or date.
    `city` is only the listing page's city: the show's own venue/address (`place`, or
    `venue`) wins, then a city named in the title. `about` is the show's description
    (defaults to `hint`). `lang`: the show's languages when the site states them
    (otherwise they're read from the title and description).
    """
    title = re.sub(r"\s+", " ", title or "").strip()
    if not title or not day or NOT_SHOWS.search(title):
        return None
    raw_title = title  # ids are made from the title as the site wrote it, so a show's id (and anyone's saved copy) never changes
    city = detect_city(place or venue) or detect_city(title) or city
    title = tidy_title(title, city)
    cat = category or guess_category(f"{title} {hint}", default)
    if cat not in CATEGORIES:
        return None
    if isinstance(price, str):
        m = re.search(r"\d[\d,]*", price)
        price = int(m.group(0).replace(",", "")) if m else None
    langs = language(cat, title, hint, place or venue) if lang is None else lang
    out = {
        "id": make_id(raw_title, day, venue),
        "title": title,
        "category": cat,
        "genres": tag_genres(cat, title, f"{hint} {venue}", langs),
        "lang": langs,
        "city": city or "Unknown",
        "venue": (venue or "").strip(),
        "date": day,
        "time": time,
        "price_from": price,
        "url": url,
        "image": image,
        "source": source,
        "about": summary(hint if about is None else about),
    }
    out.update({k: v for k, v in (extra or {}).items() if v})  # end, on_sale, organizer: only what the site really states
    return out


def collect_links(html, base_url, pattern):
    """Absolute URLs on the page whose path contains `pattern`, deduplicated."""
    soup = BeautifulSoup(html, "lxml")
    seen, out = set(), []
    candidates = [a["href"] for a in soup.find_all("a", href=True)]
    candidates += [loc.get_text(strip=True) for loc in soup.find_all("loc")]  # XML sitemaps
    for raw in candidates:
        href = urljoin(base_url, raw).split("?")[0].split("#")[0]
        if pattern in href and href not in seen and href.rstrip("/") != base_url.rstrip("/"):
            seen.add(href)
            out.append(href)
    return out


def now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---------------------------------------------------------------- generic extraction

def extract_jsonld_events(html):
    """Every schema.org Event object found in JSON-LD blocks."""
    soup = BeautifulSoup(html, "lxml")
    found = []
    for tag in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(tag.string or "")
        except (json.JSONDecodeError, TypeError):
            continue
        stack = [data]
        while stack:
            node = stack.pop()
            if isinstance(node, list):
                stack.extend(node)
            elif isinstance(node, dict):
                t = node.get("@type", "")
                types = t if isinstance(t, list) else [t]
                if any("Event" in str(x) for x in types):
                    found.append(node)
                for key in ("@graph", "itemListElement", "item", "mainEntity", "subEvent"):
                    if key in node:
                        stack.append(node[key])
    return found


def jsonld_to_event(node, source, city=None, category=None, page_url="", default=None):
    loc = node.get("location") or {}
    if isinstance(loc, list):
        loc = loc[0] if loc else {}
    venue, place = "", ""
    if isinstance(loc, dict):
        venue = loc.get("name") or ""
        addr = loc.get("address")
        if isinstance(addr, dict):
            addr = ", ".join(str(addr.get(k) or "") for k in ("streetAddress", "addressLocality"))
        place = f"{venue}, {addr if isinstance(addr, str) else ''}"
    offers = node.get("offers") or {}
    if isinstance(offers, list):
        offers = offers[0] if offers else {}
    price = offers.get("lowPrice") or offers.get("price") if isinstance(offers, dict) else None
    image = node.get("image")
    if isinstance(image, list):
        image = image[0] if image else None
    if isinstance(image, dict):
        image = image.get("url")
    start = node.get("startDate") or ""
    day, time = parse_date(start)
    if re.search(r"T05:30(:00)?$", start):
        time = ""  # BookMyShow writes date-only shows as midnight UTC, i.e. 05:30 IST; the real time is unknown
    genre = node.get("genre") or ""
    lang = node.get("inLanguage") or ""  # schema.org's own field, when a site fills it in
    if isinstance(lang, dict):
        lang = lang.get("name") or ""
    hint = " ".join(" ".join(map(str, v)) if isinstance(v, list) else str(v)
                    for v in (node.get("description", ""), genre, lang))
    extra = {}
    start_local = ist_iso(start)
    end_local = ist_iso(node.get("endDate"))
    if time and start_local and end_local and end_local > start_local:  # an end time only means something next to a real start time
        extra["end"] = end_local
    sale = [ist_iso(o.get("validFrom")) for o in _offer_list(node.get("offers")) if isinstance(o, dict)]
    sale = min((x for x in sale if x), default="")
    if sale and (not start_local or sale < start_local):
        extra["on_sale"] = sale
    extra["organizer"] = real_organizer(node.get("organizer"))
    extra["organizer_url"] = organizer_url(node.get("organizer")) if extra["organizer"] else ""
    return event(node.get("name"), day, source, city, category, venue, time, price,
                 node.get("url") or page_url, image, hint=hint, default=default, place=place,
                 about=node.get("description") or "", extra=extra)


def _offer_list(offers):
    """Every Offer inside an offers value (one Offer, a list, or an AggregateOffer holding a list)."""
    out = []
    for o in offers if isinstance(offers, list) else [offers]:
        if isinstance(o, dict):
            out.append(o)
            out.extend(_offer_list(o.get("offers")) if o.get("offers") else [])
    return out


_MONTH = r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?"


def labelled_event(html, source, city, category, page_url, default=None):
    """Last resort for a show page that names its date only once its scripts have run, as labelled fields on the page:
    "Date / March 20, 2027", "Showtime / 19:30", "Venue / The Grand Theatre" (NMACC's newest pages carry no JSON-LD
    until later; 'Agam Live in Mumbai' was missed this way in Dec 2026). Reads the rendered page's text, never guesses:
    no labelled date, no show. A range ('January 21 - 31, 2027') gives its first day."""
    soup = BeautifulSoup(html, "lxml")
    for t in soup(["script", "style", "noscript"]):
        t.decompose()
    lines = [l.strip() for l in soup.get_text("\n").split("\n") if l.strip()]

    def after(*labels):
        for i, l in enumerate(lines[:-1]):
            if l.rstrip(":").lower() in labels:
                return lines[i + 1]
        return ""
    raw = after("date", "dates", "event date")
    m = re.search(rf"({_MONTH})\s+(\d{{1,2}})(?:\s*[-–]\s*(?:{_MONTH}\s+)?\d{{1,2}})?,?\s+(20\d{{2}})", raw, re.I) or \
        re.search(rf"(\d{{1,2}})(?:\s*[-–]\s*\d{{1,2}})?\s+({_MONTH}),?\s+(20\d{{2}})", raw, re.I)
    if not m:
        return None
    a, b, y = m.groups()
    day, _ = parse_date(f"{a} {b} {y}")
    tm = re.search(r"\b(\d{1,2}:\d{2})(\s*[AP]M)?", after("showtime", "time", "show time", "timing", "timings"), re.I)
    time = ""
    if tm:
        _, time = parse_date(f"{day} {tm.group(0)}") if tm.group(2) else (None, tm.group(1).zfill(5))
    venue = after("venue", "location")
    og = lambda k: (soup.find("meta", property=k) or soup.find("meta", attrs={"name": k}) or {}).get("content")  # noqa: E731
    h1 = soup.find("h1")
    title = (h1.get_text(" ", strip=True) if h1 else "") or og("og:title") or ""
    title = re.sub(r"\s*[|·-]\s*(Performing Arts|Nita Mukesh Ambani|NMACC|thumpN|SkillBox|District|BookMyShow).*$", "", title, flags=re.I)
    title = title.strip().strip("'\"‘’“”").strip()
    desc = og("og:description") or og("description") or ""
    body = " ".join(lines[lines.index(raw) + 1:][:40]) if raw in lines else ""
    return event(title, day, source, city, category, venue, time, None, page_url, og("og:image"),
                 hint=f"{desc} {body}", default=default, place=venue, about=body[:1200] or None)


def meta_event(html, source, city, category, page_url, default=None):
    """Fallback for detail pages without JSON-LD: og:title + a date in the description."""
    soup = BeautifulSoup(html, "lxml")
    og = lambda k: (soup.find("meta", property=k) or soup.find("meta", attrs={"name": k}) or {}).get("content")  # noqa: E731
    title = og("og:title") or (soup.title.string if soup.title else "")
    title = re.sub(r"\s*[|·-]\s*(thumpN|SkillBox|NMACC|District|BookMyShow).*$", "", title or "", flags=re.I)
    desc = og("description") or og("og:description") or ""
    m = re.search(r"\b(\d{1,2}\s+\w{3,9}\s+20\d{2}|\w{3,9}\s+\d{1,2},?\s+20\d{2}|20\d{2}-\d{2}-\d{2})", desc)
    day, time = parse_date(m.group(1)) if m else (None, "")
    venue = ""
    vm = re.search(r"\bat\s+(.+?),\s*(?:" + "|".join(re.escape(c) for c in CITIES) + r")\b", desc)
    if vm:
        venue = vm.group(1)
    return event(title, day, source, city, category, venue, time, None, page_url,
                 og("og:image"), hint=desc, default=default, place=f"{venue}, {desc}")
