"""
Pages for search engines (and for people who arrive from a search).

The dashboard is one JavaScript page, which Google reads poorly. So every collector run also
writes plain HTML with real content:

  /shows/<name>-<id>/       one page per show in a city, with every date and venue it runs,
                            and schema.org Event data so Google can show it as an event
  /<city>/                  what's on in a city, soonest first
  /<city>/<category>/       the same for music, theatre, sports or stand-up
  /<city>/this-weekend/     what's on from Friday to Sunday
  /<city>/today/, /<city>/tomorrow/   what's on that day
  /<city>/halloween/, /diwali/, /new-years-eve/   occasion pages (only while on and with 3+ shows)
  /<town>/                  satellite towns (Noida, Gurugram, Ghaziabad...) filed under their metro
  /cities/                  every city (the way crawlers find them from the home page)
  /about/                   what gigsnshows is and where the listings come from (for people and AI assistants)
  /sitemap.xml, /robots.txt, /llms.txt

All of it is rebuilt from data/events.json each run; pages for shows or cities that have gone
are deleted. The paths written are kept in seo-manifest.json so only those are removed.
(The per-show share pages in /s/ are for link previews and forward people to the dashboard;
they're marked noindex so these pages are the ones that get found.)
"""

import hashlib
import html
import json
import re
import shutil
import unicodedata
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import quote, urlencode

try:
    from . import seo_movies
except ImportError:  # run as a plain module
    import seo_movies

from .genres import catalog

SITE = "https://gigsnshows.com"
BRAND_ALT = ["Gigs and Shows", "Gigs n Shows", "GigsnShows", "Gigs & Shows", "gigsandshows", "gigsnshows.com"]  # what people type for the site
SAME_AS = ["https://github.com/gigsnshows/gigsnshows"]  # add the Instagram / LinkedIn pages here once they exist
MANIFEST = "seo-manifest.json"
ENDED = "seo-ended.json"  # show page path -> date the show ended; kept for ENDED_KEEP_DAYS
# An ended page stays for people who follow an old link, but is kept out of Google ("noindex"): thousands of pages saying
# "this event has ended" read as thin, low-value pages, and Google judges a site by its pages as a whole.
NOINDEX = '<meta name="robots" content="noindex, follow">'
ENDED_KEEP_DAYS = 30
MOVED = "seo-moved.json"  # old show page path -> [its current path, date it moved]; a redirect is kept MOVED_KEEP_DAYS
MOVED_KEEP_DAYS = 120
LASTMOD = "seo-lastmod.json"  # path -> [content hash, date it last really changed]
CATEGORIES = {  # key -> (url slug, page heading, short label)
    "music": ("music", "Live music", "music"),
    "theatre": ("theatre", "Theatre", "theatre"),
    "sports": ("sports", "Sports", "sports"),
    "comedy": ("stand-up", "Stand-up comedy", "stand-up"),
}
GENRE_LABELS = {slug_: label for entries in catalog().values() for slug_, label in entries}  # "theatre-hindi" -> "Hindi"
SCHEMA_TYPE = {"music": "MusicEvent", "theatre": "TheaterEvent", "sports": "SportsEvent", "comedy": "ComedyEvent"}
MAX_ON_CITY_PAGE = 500  # Mumbai alone has 330+ upcoming shows; at 150 the A. R. Rahman concert (1 Nov) was not on its page
GRADIENT = "linear-gradient(90deg,#0a84ff,#8b5cf6 50%,#ff2d95)"

THEME_JS = """<script>
  (function () {
    var t = "";
    try { t = localStorage.getItem("gns-theme") || ""; } catch (e) {}
    if (t !== "light" && t !== "dark") t = "dark";   // no saved choice: dark, the site's look (the toggle switches to light and remembers it)
    document.documentElement.setAttribute("data-theme", t);
  })();
</script>
"""

GA_ID = "G-GD04SMDFR3"  # the same Google Analytics property as the app (index.html)

# Counting on the pages people land on from search: the app has had this, these pages had none, so nobody knew how many
# search visitors went on to a ticket seller. Two layers, the same as the app and as the privacy page describes:
#  - our own cookie-free daily totals (api.gigsnshows.com/hit): one visit for the show's city, and one per ticket button
#    used, by seller. Skipped for Do Not Track / Global Privacy Control.
#  - Google Analytics for every visitor (never for ads), loaded after the page has finished loading so it never slows it.
#    Skipped for Do Not Track / Global Privacy Control, or for anyone who turned it off on the privacy page.
COUNT_JS = """<script>
(function () {
  if (!/(^|\\.)gigsnshows\\.com$/.test(location.hostname)) return;
  var own = navigator.doNotTrack !== "1" && !navigator.globalPrivacyControl, src = "", consent = "";
  try { src = new URLSearchParams(location.search).get("utm_source") || ""; } catch (e) {}
  try { consent = localStorage.getItem("whatsOn.analyticsConsent") || ""; } catch (e) {}
  var ga = own && consent !== "denied";
  function count(f) {
    if (!own) return;
    try {
      var host = ""; try { host = new URL(document.referrer).hostname; } catch (e) {}
      var b = { r: host, s: src, w: innerWidth }; for (var k in f) b[k] = f[k];
      fetch("https://api.gigsnshows.com/hit", { method: "POST", body: JSON.stringify(b), mode: "no-cors", credentials: "omit", keepalive: true }).catch(function () {});
    } catch (e) {}
  }
  window.dataLayer = window.dataLayer || [];
  function gtag() { window.dataLayer.push(arguments); }
  if (ga) {
    gtag("consent", "default", { analytics_storage: "granted", ad_storage: "denied", ad_user_data: "denied", ad_personalization: "denied" });
    gtag("js", new Date()); gtag("config", "__GA__");
    var load = function () { var s = document.createElement("script"); s.async = true; s.src = "https://www.googletagmanager.com/gtag/js?id=__GA__"; document.head.appendChild(s); };
    if (document.readyState === "complete") load(); else addEventListener("load", load);
  }
  var city = document.body.getAttribute("data-city");
  if (city) count({ c: city });
  document.addEventListener("click", function (ev) {
    var a = ev.target.closest && ev.target.closest("a[data-ticket]");
    if (!a) return;
    var seller = a.getAttribute("data-ticket");
    count({ e: "ticket:" + seller.toLowerCase().replace(/[^a-z0-9]+/g, "-") });
    if (ga) gtag("event", "ticket_click", { platform: seller, item_name: ((document.querySelector("h1") || {}).textContent || document.title).slice(0, 100), via: "show_page" });
  });
})();
</script>
""".replace("__GA__", GA_ID)

CSS = """
:root{color-scheme:dark;--bg:#000;--ink:rgba(255,255,255,.94);--ink2:rgba(235,235,245,.62);--ink3:rgba(235,235,245,.35);--line:rgba(84,84,88,.65);--glow:#0a84ff;--neon:#ff2d95;--on-ink:#000;--fill:rgba(255,255,255,.04);--fill-2:rgba(255,255,255,.12);--bg-3:#1c1c1e;
--font:-apple-system,BlinkMacSystemFont,"SF Pro Text","Helvetica Neue",Helvetica,Arial,sans-serif;--brand:"Outfit",var(--font)}
:root[data-theme=light]{color-scheme:light;--bg:#f5f5f7;--ink:rgba(0,0,0,.92);--ink2:rgba(60,60,67,.74);--ink3:rgba(60,60,67,.46);--line:rgba(60,60,67,.2);--on-ink:#fff;--fill:#fff;--fill-2:rgba(0,0,0,.08);--bg-3:#e5e5ea}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font-family:var(--font);line-height:1.55;-webkit-font-smoothing:antialiased}
a{color:var(--ink)}.wrap{max-width:860px;margin:0 auto;padding:0 16px}
header{padding:18px 0;border-bottom:1px solid var(--line)}header .wrap{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap}
.home{font-family:var(--brand);font-weight:700;font-size:1.35rem;text-decoration:none;background:GRADIENT;-webkit-background-clip:text;background-clip:text;color:transparent}
.top a{color:var(--ink2);text-decoration:none;font-size:.9rem;margin-left:16px}.top a:hover{color:var(--ink)}
main{padding:24px 0 48px}.crumbs{font-size:.85rem;color:var(--ink3);margin:0 0 14px}.crumbs a{color:var(--ink2);text-decoration:none}
h1{font-family:var(--brand);font-size:2rem;line-height:1.15;margin:0 0 8px}h2{font-size:1.15rem;margin:32px 0 10px}
.meta{color:var(--ink2);margin:0 0 14px}.lead{color:var(--ink2);margin:0 0 18px}.src{color:var(--ink3);font-size:.92rem;margin:0 0 18px}.src a{color:var(--ink2)}details.faq{margin:28px 0 8px;border-top:1px solid var(--line);padding-top:14px}details.faq summary{cursor:pointer;font-weight:600;color:var(--ink2)}details.faq h3{font-size:1rem;margin:16px 0 4px}details.faq p{color:var(--ink2);margin:0}
.poster{width:100%;aspect-ratio:16/9;max-height:420px;object-fit:cover;border-radius:14px;margin:0 0 18px;background:var(--bg-3)}
.tags{display:flex;flex-wrap:wrap;gap:8px;margin:0 0 16px}.tag{padding:3px 11px;border-radius:999px;background:var(--fill-2);font-size:.8rem;font-weight:600}
.dates{list-style:none;margin:0;padding:0;display:grid;gap:10px}.dates li{display:flex;align-items:center;justify-content:space-between;gap:12px;padding:12px 14px;border:1px solid var(--line);border-radius:12px;background:var(--fill)}
.dates b{display:block}.dates span{color:var(--ink2);font-size:.9rem}.dates a.cal{display:inline-block;margin:4px 0 0 10px;color:var(--ink2);font-size:.85rem}.dates a.cal:hover{color:var(--ink)}
.btn{display:inline-block;padding:11px 20px;border-radius:999px;background:var(--ink);color:var(--on-ink);font-weight:700;text-decoration:none;white-space:nowrap}
.btn.alt{background:transparent;color:var(--ink);border:1px solid var(--line)}.cta{display:flex;flex-wrap:wrap;gap:10px;margin:22px 0}
.cats{display:flex;flex-wrap:wrap;gap:8px;margin:0 0 20px}.cats a{padding:7px 14px;border-radius:999px;border:1px solid var(--line);text-decoration:none;font-size:.9rem}.cats a[aria-current]{background:var(--ink);color:var(--on-ink);border-color:var(--ink)}
.list{list-style:none;margin:0;padding:0;display:grid;gap:12px}.list li{display:flex;gap:14px;align-items:center;padding:10px;border:1px solid var(--line);border-radius:14px;background:var(--fill)}
.list img{width:92px;height:56px;object-fit:cover;border-radius:8px;flex:none;background:var(--bg-3)}.list a.t{font-weight:600;text-decoration:none;display:block}.list p{margin:2px 0 0;color:var(--ink2);font-size:.88rem}
.faq h3{font-size:1rem;margin:20px 0 4px}.faq p{margin:0;color:var(--ink2)}.more{display:flex;flex-wrap:wrap;gap:8px 14px;list-style:none;padding:0;margin:0}.more a{color:var(--ink2)}.upd{color:var(--ink3);font-size:.85rem;margin:0 0 16px}
.cities{columns:2;list-style:none;padding:0}.cities li{margin:6px 0}.cities a{text-decoration:none}.cities small{color:var(--ink3)}
.stats{width:100%;border-collapse:collapse;margin:8px 0 20px;font-size:.95rem}.stats th,.stats td{text-align:left;padding:8px 10px;border-bottom:1px solid var(--line,rgba(128,128,128,.25))}.stats th{color:var(--ink3);font-weight:600}.stats td:not(:first-child),.stats th:not(:first-child){text-align:right}.stats td:nth-child(2):last-child{text-align:left}
footer{border-top:1px solid var(--line);padding:22px 0;color:var(--ink3);font-size:.85rem}footer a{color:var(--ink2);margin-right:16px;text-decoration:none}
.ncity h2 small{color:var(--ink3);font-weight:400}.ncity .mine{margin-left:10px;padding:2px 9px;border-radius:999px;background:var(--glow);color:#fff;font-size:.72rem;font-weight:700;vertical-align:middle}.ncity p a{color:var(--ink2);font-size:.9rem}
@media(max-width:560px){h1{font-size:1.6rem}.cities{columns:1}.dates li{flex-direction:column;align-items:flex-start}}
""".replace("GRADIENT", GRADIENT)

FONT = '<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin><link href="https://fonts.googleapis.com/css2?family=Outfit:wght@600;700&display=swap" rel="stylesheet">'


def clip(text, limit):
    """Shorten at a word boundary, the length search results show."""
    text = re.sub(r"\s+", " ", text or "").strip()
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0].rstrip(".,;:!-–| ") + "…"


def esc(x):
    return html.escape(str(x if x is not None else ""), quote=True)


def slug(text, limit=60):
    t = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode().lower()
    t = re.sub(r"[^a-z0-9]+", "-", t).strip("-")[:limit].strip("-")
    return t or "show"


def show_key(title):  # the same grouping the dashboard uses: one show, however many dates or venues
    return re.sub(r"[^a-z0-9]", "", re.sub(r"\|.*$", "", (title or "").lower()))


def when(e, with_year=False):
    d = datetime.strptime(e["date"], "%Y-%m-%d")
    out = f"{d:%a} {d.day} {d:%b}" + (f" {d.year}" if with_year else "")
    if e.get("time"):
        h, m = map(int, e["time"].split(":"))
        out += f", {h % 12 or 12}{f':{m:02d}' if m else ''} {'pm' if h >= 12 else 'am'}"
    return out


def _vkey(name):
    """A venue name with case, punctuation, '&'/'and', 'center'/'centre' and a leading 'The' ignored, so spelling variants meet."""
    k = name.lower().replace("&", " and ")
    k = re.sub(r"\bcenter\b", "centre", k)
    k = re.sub(r"[^a-z0-9]+", " ", k).strip()
    return re.sub(r"^the ", "", k)


# Different names for one and the same place. Separate branches (The Piano Man in Saket and in Gurugram) are deliberately NOT merged.
VENUE_SAME = {
    "Prithvi House": "Prithvi Theatre", "Prithvi Cafe": "Prithvi Theatre",
    "Backspace Todi Mills": "Backspace", "Backspace Pune": "Backspace", "Backspace Ahmedabad": "Backspace",
    "The Piano Man Gurugram, 32nd Avenue": "The Piano Man Gurugram",
    "The Piano Man Eldeco Centre, Saket": "The Piano Man Saket", "The Piano Man New Delhi (Eldeco Centre)": "The Piano Man Saket",
    "Jio World Garden, BKC": "Jio World Garden", "The Comedy Theatre, Indiranagar": "The Comedy Theatre - Indiranagar, Bangalore",
    "Phoenix Market City": "Phoenix Marketcity", "Phoenix Market City, Whitefield": "Phoenix Marketcity",
    "Sunburn Union Bangalore": "Sunburn Union", "Kalagrama (Backside Bangalore University)": "Kalagrama Bengaluru University",
    "Tripura Vasini, Palace Grounds": "Tripura Vasini White Petals", "Chimbai Village Theatre by JGS": "Chimbai Village Theatre",
    "CIDCO Exhibition Center": "CIDCO Exhibition & Convention Centre", "Funkaar Studio": "Funkaar",
    "Ink A Laugh Standup Comedy Club vile parle west": "Ink-A-Laugh Comedy Club",
    "The Stables - Peninsula Redpine": "The Stables", "The Stables India": "The Stables",
    "Balgandharva Natyagruh": "Bal Gandharva Rang Mandir", "The High Spirits Cafe": "High Spirits Cafe", "High Spirits": "High Spirits Cafe",
    "Laugh and Vibe Club, Koregaon Park": "Laugh and Vibe Club", "Mahalakshmi Lawns, Kharadi": "Mahalakshmi Lawns",
    "Comedy County by HITCHIN": "Comedy County", "JLN Stadium, Gate No. 1": "JLN Stadium", "JLN STADIUM GATE 1": "JLN Stadium",
    "Yashobhoomi Convention Centre": "Yashobhoomi", "Kala Mandir Auditorium": "Kala Mandir",
    "Kolkata Centre for Creativity (KCC)": "Kolkata Centre for Creativity", "Vivekananda Yuba Bharati Krirangan (VYBK)": "Vivekananda Yuba Bharati Krirangan",
    "Gachibowli": "Gachibowli Stadium", "Hard Rock Cafe Hitech City Hyderabad": "Hard Rock Cafe", "Insomnia Night Club, Khajaguda": "Insomnia",
    "Lake Shore Mall - Y Junction": "Lake Shore Mall", "Lake Shore Mall, Y Junction": "Lake Shore Mall",
    "The Street Comedy Club Hyderabad": "The Street Comedy Club", "Studio XO Bar": "Studio XO",
    "Comedy Cottage and Coco Events": "Comedy Cottage & Events", "Lucknow Events Club (LEC)": "Lucknow Events Club",
    "Mahakavi Kalidas Kalamandir": "Mahakavi Kalidas Kala Mandir",
}
VENUE_ALIASES = {_vkey(k): v for k, v in VENUE_SAME.items()}
VENUE_PREFIXES = (("unvrs club", "UNVRS Club"),)
VENUE_NAMES = {}  # (city, _vkey) -> the spelling most listings use; filled by build_venue_names() for each run


def canon_venue(raw, city=None):
    if not raw:
        return raw
    k = _vkey(raw)
    if k in VENUE_ALIASES:
        return VENUE_ALIASES[k]
    for pre, name in VENUE_PREFIXES:
        if k.startswith(pre):
            return name
    return VENUE_NAMES.get((city, k), raw)


def venue_short(e):
    return canon_venue(re.split(r"[:|]", e.get("venue") or "")[0].strip(), e.get("city"))


def build_venue_names(events):
    """Pick one spelling per venue and city (not the SHOUTING one, then the most used), so 'THE HUMMING TREE' and 'The Humming Tree' are one venue."""
    seen = defaultdict(Counter)
    for e in events:
        raw = re.split(r"[:|]", e.get("venue") or "")[0].strip()
        if raw and _vkey(raw) not in VENUE_ALIASES:
            seen[(e.get("city"), _vkey(raw))][raw] += 1
    VENUE_NAMES.clear()
    for key, c in seen.items():
        VENUE_NAMES[key] = sorted(c, key=lambda r: (r.isupper(), -c[r], r))[0]


def tagged(url):
    """Ticketing links carry utm_source=gigsnshows so the seller sees the visits we send in their own analytics."""
    if not url or "utm_source=" in url or not url.startswith("http"):
        return url
    return url + ("&" if "?" in url else "?") + "utm_source=gigsnshows&utm_medium=referral"


def link_for(e):
    links = e.get("links") or {e["source"]: e.get("url")}
    src = (e.get("sources") or [e["source"]])[0]
    return tagged(links.get(src) or e.get("url") or ""), re.sub(r" (Plays|Sports)$", "", src)


def gcal_url(e, page):
    """An add-to-Google-Calendar link for one date; the dashboard's own button makes the same link (and a .ics file)."""
    hours = 3 if e["category"] == "sports" else 2
    if e.get("time"):
        start = datetime.strptime(f'{e["date"]} {e["time"]}', "%Y-%m-%d %H:%M")
        dates = f"{start:%Y%m%dT%H%M%S}/{start + timedelta(hours=hours):%Y%m%dT%H%M%S}"
    else:
        day = datetime.strptime(e["date"], "%Y-%m-%d")
        dates = f"{day:%Y%m%d}/{day + timedelta(days=1):%Y%m%d}"
    tickets = link_for(e)[0]
    q = {"action": "TEMPLATE", "text": e["title"], "dates": dates,
         "details": "\n".join(x for x in [f"Tickets: {tickets}" if tickets else "", f"On gigsnshows: {page}"] if x),
         "location": ", ".join(x for x in [e.get("venue"), e.get("city")] if x)}
    if e.get("time"):
        q["ctz"] = "Asia/Kolkata"
    return "https://calendar.google.com/calendar/render?" + urlencode(q)


def sized(url, w):
    """Posters are full-size on the ticketing sites (1,280 to 4,000 px, 100 to 650 KB); the resizer returns a small WebP."""
    if not url or not url.startswith("http"):
        return url
    return f"https://wsrv.nl/?url={quote(url, safe='')}&w={w}&output=webp&q=72&we"


IMG_FALLBACK = "if(this.dataset.o){this.src=this.dataset.o;this.removeAttribute('data-o')}"


def img_tag(url, w, attrs="", alt="", loading="lazy"):
    """A resized poster that falls back to the original if the resizer fails."""
    return f'<img {attrs}src="{esc(sized(url, w))}" data-o="{esc(url)}" alt="{alt}" loading="{loading}" onerror="{esc(IMG_FALLBACK)}">'


def thumb(url):
    return img_tag(url, 160, 'width="92" height="56" ') if url else ""


def from_price(price):
    return f" · from ₹{int(price):,}" if price else ""


NOUN = {None: "live shows", "music": "live music shows", "theatre": "theatre shows", "sports": "sports events", "comedy": "stand-up comedy shows"}


# How people name these in a search box ("stand up comedy shows in delhi this weekend", "events in pune tonight"): used
# in page titles, headings and descriptions, which until 23 Nov said only "Stand-up comedy in Bengaluru: what's on".
SEARCH_NAME = {None: "Events", "music": "Concerts and live music", "theatre": "Plays and theatre",
               "comedy": "Stand-up comedy shows", "sports": "Sports events"}
PLURAL = {"music": ("music gig", "music gigs"), "comedy": ("comedy show", "comedy shows"),
          "theatre": ("play", "plays"), "sports": ("sports event", "sports events")}


def kinds_text(pool):
    """'12 music gigs, 4 comedy shows and 1 play'"""
    counts = Counter(s.category for s in pool)
    return human_list([f"{n} {PLURAL[k][n != 1]}" for k, n in sorted(counts.items(), key=lambda x: (-x[1], x[0])) if k in PLURAL])


def from_text(pool):
    prices = [s.price for s in pool if s.price]
    return f", tickets from {rupees(min(prices))}" if prices else ""


def soon_counts(pool, today):
    """(tonight, next 7 days, this weekend, weekend window) for one page's shows."""
    t, wk_end = today.isoformat(), (today + timedelta(days=6)).isoformat()
    a, b = weekend_window(today)
    return (shows_between(pool, t, t), shows_between(pool, t, wk_end), shows_between(pool, a.isoformat(), b.isoformat()), (a, b))


KIND = {"music": "concert", "theatre": "play", "comedy": "comedy show", "sports": "match"}  # the word people type after a name
ALIASES_FILE = Path(__file__).resolve().parent.parent / "seo-aliases.json"


def load_aliases():
    """seo-aliases.json: {"Show name": ["other spelling", ...]}. Keys starting with _ are notes."""
    try:
        raw = json.loads(ALIASES_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {show_key(k): [a for a in v if a] for k, v in raw.items() if not k.startswith("_") and isinstance(v, list)}


ALIASES = load_aliases()


def aliases_for(title):
    """Other spellings people search for, matched on the start of the show name."""
    key = show_key(title)
    for k, names in ALIASES.items():
        if k and key.startswith(k):
            return names
    return []


KIND_WORDS = ("concert", "tour", "live", "show", "play", "match", "tickets", "fest", "festival", "night", "comedy", "league")


def kind_word(show):
    """" concert" / " play" / ... only for a short name that doesn't already say what it is."""
    k = KIND.get(show.category)
    t = show.title.lower()
    if not k or len(show.title) > 30 or any(re.search(rf"\b{w}", t) for w in KIND_WORDS):
        return ""
    return " " + k


SMALL_WORDS = {"in", "of", "the", "at", "and", "on", "to", "for", "a", "by", "with", "x"}


def calm_caps(name):
    """'KHALID LIVE IN DELHI NCR' -> 'Khalid Live in Delhi NCR' for the search-result title; names already in mixed case are left alone."""
    letters = [c for c in name if c.isalpha()]
    if len(letters) < 8 or not name.isupper():
        return name
    return " ".join(w.lower() if w.lower() in SMALL_WORDS else w if len(w) <= 3 else w.capitalize() for w in name.split(" "))


def human_list(items):
    items = [str(x) for x in items]
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def rupees(n):
    return f"₹{int(n):,}"


def day_label(iso):
    d = datetime.strptime(iso, "%Y-%m-%d")
    return f"{d:%a} {d.day} {d:%b}"


def breadcrumb_ld(trail):
    """trail: [(name, path), ...] from the home page down."""
    return {"@context": "https://schema.org", "@type": "BreadcrumbList",
            "itemListElement": [{"@type": "ListItem", "position": i + 1, "name": n, "item": f"{SITE}/{p}"} for i, (n, p) in enumerate(trail)]}


def weekend_window(today):
    """Friday to Sunday of this week (from today on, if it is already the weekend)."""
    wd = today.weekday()
    friday = today - timedelta(days=wd - 4) if wd >= 4 else today + timedelta(days=4 - wd)
    return max(today, friday), friday + timedelta(days=2)


def weekend_label(a, b):
    return f"{a:%a} {a.day} {a:%b} to {b:%a} {b.day} {b:%b}"


def shows_between(pool, a, b):
    out = []
    for s in pool:
        days = [e["date"] for e in s.events if a <= e["date"] <= b]
        if days:
            out.append((min(days), s))
    return [s for _, s in sorted(out, key=lambda x: (x[0], x[1].first.get("time") or ""))]


def next_item(s):
    return "%s (%s, %s)" % (clip(s.title, 60), day_label(s.first["date"]), venue_short(s.first))


def venue_item(venue, n):
    return "%s (%d show%s)" % (venue, n, "" if n == 1 else "s")


def faq_for(city, pool, today, category=None):
    """Plain questions with factual answers worked out from the listings: for people, search engines and AI assistants.
    Every number comes from the data on the page; nothing is estimated."""
    noun = NOUN[category]
    qa = []
    tonight, week, wk, (a, b) = soon_counts(pool, today)
    if tonight:
        qa.append((f"What {noun} are on in {city} tonight?",
                   f"{len(tonight)} {'is' if len(tonight) == 1 else 'are'} listed for today, {today:%A} {today.day} {today:%B}, including {human_list([clip(s.title, 60) for s in tonight[:3]])}."))
    if week and len(week) > len(tonight):
        qa.append((f"What {noun} are on in {city} this week?",
                   f"{len(week)} {'is' if len(week) == 1 else 'are'} listed in the next seven days, {today.day} {today:%b} to {(today + timedelta(days=6)).day} {(today + timedelta(days=6)):%b}."))
    if wk:
        qa.append((f"What {noun} are on in {city} this weekend?",
                   f"{len(wk)} {'is' if len(wk) == 1 else 'are'} listed for {weekend_label(a, b)}, including {human_list([clip(s.title, 60) for s in wk[:3]])}. "
                   f"The full list is on the this weekend page for {city}."))
    if pool:
        nxt = pool[:3]
        qa.append((f"Which {noun} are coming up next in {city}?",
                   f"The next ones are {human_list([next_item(s) for s in nxt])}. "
                   f"{len(pool)} upcoming {noun} are listed in {city} in total."))
    venues = Counter(venue_short(s.first) for s in pool if venue_short(s.first)).most_common(4)
    if len(venues) >= 2 and venues[0][1] >= 2:
        qa.append((f"Which venues in {city} have the most {noun}?",
                   f"The busiest venues right now are {human_list([venue_item(v, n) for v, n in venues if n >= 2])}."))
    prices = sorted(s.price for s in pool if s.price)
    if len(prices) >= 3:
        qa.append((f"How much do tickets for {noun} in {city} cost?",
                   f"Of the {len(prices)} listed with a price, tickets start from {rupees(prices[0])}, and half of them start at {rupees(prices[len(prices) // 2])} or less. "
                   "These are the \"from\" prices shown by the ticketing sites when we last checked; the final price depends on the seat or ticket type."))
    sellers = [n for n, _ in Counter(link_for(s.first)[1] for s in pool if link_for(s.first)[0]).most_common(5)]
    if sellers:
        qa.append((f"Where can I book tickets for {noun} in {city}?",
                   f"gigsnshows does not sell tickets. Every listing links to the seller: for {city} that is mostly {human_list(sellers)}. Dates and prices are refreshed several times a day."))
    if category is None and pool:
        cats = Counter(s.category for s in pool)
        parts = [f"{cats[k]} {CATEGORIES[k][2]}" for k in CATEGORIES if cats[k]]
        qa.append((f"What kinds of live events can I find in {city}?", f"{human_list(parts)} listings, from concerts and gigs to plays, stand-up comedy and sports."))
    return qa


def faq_html(qa, heading):
    if not qa:
        return ""
    items = "".join(f"<h3>{esc(q)}</h3><p>{esc(a)}</p>" for q, a in qa)
    return f'<section class="faq"><h2>{esc(heading)}</h2>{items}</section>'


def faq_details(qa):
    """A show page's questions, folded away under one line: the answers mostly restate the page, so they stay out of
    the reader's way but are still there for search engines and for anyone who opens them."""
    if not qa:
        return ""
    items = "".join(f"<h3>{esc(q)}</h3><p>{esc(a)}</p>" for q, a in qa)
    return f'<details class="faq"><summary>Questions about this show</summary>{items}</details>'


def faq_ld(qa):
    return {"@context": "https://schema.org", "@type": "FAQPage",
            "mainEntity": [{"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}} for q, a in qa]} if qa else None


def show_faq(show):
    """Direct answers about one show, worked out from its listing. These are the questions people (and AI assistants) ask."""
    f, t, city = show.first, show.title, show.city
    qa = []
    if len(show.events) == 1:
        qa.append((f"When is {t} in {city}?", f"{t} is on {when(f, True)} at {venue_short(f) or city}, {city}."))
    else:
        shown = "; ".join(f"{when(e, True)} at {venue_short(e) or e['city']}" + (f", {e['city']}" if e["city"] != city else "") for e in show.events[:8])
        qa.append((f"When is {t} in {city}?", f"{t} has {len(show.events)} listed dates in {city}: {shown}" + ("; and more." if len(show.events) > 8 else ".")))
    venues = list(dict.fromkeys(venue_short(e) for e in show.events if venue_short(e)))
    if venues:
        qa.append((f"Where is {t} being held?", f"At {human_list(venues[:4])}, {city}."))
    sellers = list(dict.fromkeys(link_for(e)[1] for e in show.events))
    prices = [e["price_from"] for e in show.events if e.get("price_from")]
    if prices:
        qa.append((f"How much are tickets for {t}?", f"Tickets start from ₹{int(min(prices)):,}, as listed by {sellers[0]} when this page was built. The final price depends on the seat or tier and can change, so check the seller before booking."))
    qa.append((f"Where can I book tickets for {t}?", f"Tickets are sold by {human_list(sellers)}; the booking links are on this page. gigsnshows does not sell tickets."))
    langs = [l[:1].upper() + l[1:] for l in (f.get("lang") or []) if l]
    if langs:
        qa.append((f"What language is {t} in?", f"Listed language: {human_list(langs)}."))
    return qa


class Show:
    """Every date and venue of one show in one city."""

    def __init__(self, city, key, events):
        self.city = city
        self.events = sorted(events, key=lambda e: (e["date"], e.get("time") or ""))
        first = self.events[0]
        self.first = first
        self.title = first["title"]
        self.category = first["category"]
        self.id = hashlib.sha1(f"{city}|{key}".encode()).hexdigest()[:10]
        self.slug = f"{slug(first['title'])}-{self.id}"
        self.path = f"shows/{self.slug}/"
        self.image = next((e["image"] for e in self.events if e.get("image")), None)
        self.about = max((e.get("about") or "" for e in self.events), key=len)
        prices = [e["price_from"] for e in self.events if e.get("price_from")]
        self.price = min(prices) if prices else None
        self.genres = first.get("genres") or []


def build_shows(events):
    groups = defaultdict(list)
    for e in events:
        groups[(e["city"], show_key(e["title"]))].append(e)
    return [Show(c, k, v) for (c, k), v in groups.items() if k]


def page(title, desc, path, body, extra_head="", image=None, ld=None, noindex=False, count_city=""):
    url = f"{SITE}/{path}"
    og_image = image or f"{SITE}/og.jpg?v=2"
    ld_tags = "".join(f'<script type="application/ld+json">{json.dumps(x, ensure_ascii=False).replace("</", "<\\/")}</script>' for x in (ld or []))
    doc = f"""<!doctype html>
<html lang="en-IN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)}</title>
<meta name="description" content="{esc(desc)}">
<link rel="canonical" href="{esc(url)}">
{'<meta name="robots" content="noindex">' if noindex else '<meta name="robots" content="max-image-preview:large">'}
<meta property="og:site_name" content="gigsnshows">
<meta property="og:locale" content="en_IN">
<meta property="og:type" content="website">
<meta property="og:title" content="{esc(title)}">
<meta property="og:description" content="{esc(desc)}">
<meta property="og:url" content="{esc(url)}">
<meta property="og:image" content="{esc(og_image)}">
<meta name="twitter:card" content="summary_large_image">
{extra_head}{FONT}
{THEME_JS}<style>{CSS}</style>
{ld_tags}
</head>
<body{f' data-city="{esc(count_city)}"' if count_city else ''}>
<header><div class="wrap"><a class="home" href="/">gigsnshows</a><nav class="top"><a href="/cities/">All cities</a><a href="/">Open the app</a></nav></div></header>
<main><div class="wrap">
{body}
</div></main>
<footer><div class="wrap"><a href="/">Home</a><a href="/cities/">Cities</a>{'<a href="/artists/">Artists</a>' if ARTISTS_LIVE else ''}<a href="/about/">About</a><a href="/privacy.html">Privacy</a><a href="/list-event.html">List your event</a><a href="/contact.html">Contact</a><p>gigsnshows (Gigs and Shows) lists shows from the ticketing sites and venues linked on each page. Tickets are sold by them, not by us.</p></div></footer>
{COUNT_JS}</body>
</html>
"""
    # links into the app (/?city=...&event=...) show the same home page; search engines should not crawl or follow them
    return doc.replace('<a class="btn alt" href="/?', '<a class="btn alt" rel="nofollow" href="/?').replace('<a class="btn" href="/?', '<a class="btn" rel="nofollow" href="/?').replace('<a href="/?', '<a rel="nofollow" href="/?')


SUMMARY = {}  # show id -> our own summary of it, set while its page is written (for its event data)
ARTIST_PAGE = set()  # show ids whose performer has an artist page
PERFORMER = {}  # show id -> artist name, set while a site is being written (from the artist pages' matching)
GROUP_WORDS = re.compile(r"^the\b|\b(band|project|collective|orchestra|trio|quartet|ensemble|choir|crew|brothers|sisters)\b", re.I)


def performer_ld(name, page=True):
    """Who performs, for search engines and AI assistants: a person, or a group when the name says so. Linked to their
    artist page when they have one."""
    ld = {"@type": "PerformingGroup" if GROUP_WORDS.search(name) else "Person", "name": name}
    if page:
        ld["url"] = f"{SITE}/{artist_path(name)}"
    return ld


# Venues that programme and host their own shows, with their own sites: named as the event's organizer when the
# listing comes from them (Search Console, 4 Dec: 440 events "missing organizer").
VENUE_HOSTS = {
    "NCPA": ("National Centre for the Performing Arts (NCPA)", "https://www.ncpamumbai.com/"),
    "NMACC": ("Nita Mukesh Ambani Cultural Centre (NMACC)", "https://nmacc.com/"),
    "Prithvi Theatre": ("Prithvi Theatre", "https://prithvitheatre.org/"),
    "The Piano Man": ("The Piano Man", "https://www.thepianoman.in/"),
    "Khar Comedy Club": ("Khar Comedy Club", "https://www.kharcomedyclub.com/"),
    "G5A Warehouse": ("G5A", "https://www.g5a.org/"),
}


def event_ld(show, e):
    link, _ = link_for(e)
    ld = {"@context": "https://schema.org", "@type": SCHEMA_TYPE.get(show.category, "Event"), "name": show.title,
          "startDate": e["date"] + (f"T{e['time']}:00+05:30" if e.get("time") else ""),
          "eventStatus": "https://schema.org/EventScheduled", "eventAttendanceMode": "https://schema.org/OfflineEventAttendanceMode",
          "location": {"@type": "Place", "name": venue_short(e) or e["city"],
                       "address": {"@type": "PostalAddress", "addressLocality": e["city"], "addressCountry": "IN"}},
          "url": f"{SITE}/{show.path}"}
    if show.id in PERFORMER:
        ld["performer"] = performer_ld(PERFORMER[show.id], page=show.id in ARTIST_PAGE)
    if e.get("end") and e.get("time") and e["end"] > f"{e['date']}T{e['time']}":
        ld["endDate"] = e["end"] + ":00+05:30"  # only when the ticketing site states it
    if e.get("organizer") and e.get("organizer_url"):
        # The promoter the site names, never the ticket seller. Only with its web address: Google reports an organizer
        # without a url as an issue (Search Console, 11 Nov), and we will not invent one.
        ld["organizer"] = {"@type": "Organization", "name": e["organizer"], "url": e["organizer_url"]}
    else:
        host = next((VENUE_HOSTS[n] for n in [e.get("source")] + list(e.get("sources") or []) if n in VENUE_HOSTS), None)
        if host:
            ld["organizer"] = {"@type": "Organization", "name": host[0], "url": host[1]}
    if show.image:
        ld["image"] = [show.image]
    if SUMMARY.get(show.id) or show.about:
        ld["description"] = SUMMARY.get(show.id) or about_excerpt(show.about)  # ours whenever a page was written
    if link:
        offer = {"@type": "Offer", "url": link, "priceCurrency": "INR", "availability": "https://schema.org/InStock"}
        if e.get("price_from"):
            offer["price"] = str(int(e["price_from"]))
        if e.get("on_sale") and e["on_sale"] < f"{e['date']}T{e.get('time') or '23:59'}":
            offer["validFrom"] = e["on_sale"] + ":00+05:30"  # when tickets went on sale, as the site states
        elif e.get("first_seen") and e["first_seen"] <= e["date"]:
            offer["validFrom"] = e["first_seen"] + "T00:00:00+05:30"  # on sale at least since the day we first listed it
        ld["offers"] = offer
    return ld


ABOUT_SHOWN = 300  # characters of the ticketing site's own description shown on a show page (the app keeps it whole)


def human_days(events):
    days = sorted({e["date"] for e in events})
    a, b = date.fromisoformat(days[0]), date.fromisoformat(days[-1])
    if len(days) == 1:
        return when(events[0])
    return f"{len(days)} dates from {a:%a} {a.day} {a:%b} to {b:%a} {b.day} {b:%b}"


def show_summary(show, ctx):
    """A few sentences of our own about a show, written from what we know across every source: who performs, what kind
    of show, where and when, the price and the sellers, and how it sits among what else is on. Every word comes from the
    listings' own facts, so nothing is invented; it is what this page adds over the ticketing sites' copy."""
    f = show.first
    cat_slug, cat_head, cat_label = CATEGORIES[show.category]
    artist = ctx.get("artist")
    genres = [GENRE_LABELS.get(g, g.replace("-", " ").title()) for g in show.genres[:2]]
    title = calm_caps(show.title)
    kind = {"music": "live music show", "comedy": "stand-up comedy show", "theatre": "play", "sports": "sports event"}.get(show.category, "live show")
    if show.category == "theatre" and any("musical" in g for g in show.genres):
        kind = "musical"
    venues = list(dict.fromkeys(venue_short(e) for e in show.events if venue_short(e)))
    where = human_list(venues[:3]) if venues else show.city
    sellers = list(dict.fromkeys(link_for(e)[1] for e in show.events))
    out = []
    who = f"{artist} performs live in {show.city}" if artist and artist.lower() != show.title.lower() and artist.lower() in show.title.lower() else f"{title} is a {kind} in {show.city}"
    genres = [g for g in genres if g.lower().rstrip("s") not in kind]  # not "a musical (Musicals)"
    if genres and not artist:
        who += f" ({human_list(genres)})"
    out.append(f"{who}, at {where}, on {human_days(show.events)}.")
    if show.price:
        out.append(f"Tickets start at ₹{int(show.price):,} on {human_list(sellers)}.")
    else:
        out.append(f"Tickets are on {human_list(sellers)}.")
    if ctx.get("other_cities"):
        oc = ctx["other_cities"]
        places = human_list(oc) if len(oc) <= 4 else ", ".join(oc[:4]) + f" and {len(oc) - 4} more cities"
        out.append(f"{artist or title} also plays {places} on this tour.")
    if ctx.get("venue_count", 0) > 1:
        out.append(f"It is one of {ctx['venue_count']} upcoming shows at {venues[0]}.")
    if ctx.get("same_week", 0) > 1:
        out.append(f"There are {ctx['same_week']} {cat_label} shows in {show.city} the same week.")
    return " ".join(out)


def show_context(show, ctx):
    """What this page adds that the title, date line and buttons above don't already say, in one or two short
    sentences with the links folded in: the tour, the venue's other shows, and what else is on that week."""
    cat_slug, cat_head, cat_label = CATEGORIES[show.category]
    city_slug = slug(show.city)
    venue = venue_short(show.first)
    out = []
    oc = ctx.get("other_cities") or []
    tour_url = ctx.get("artist_url") or ctx.get("tour_url")
    if oc and tour_url:
        named = human_list(oc) if len(oc) <= 3 else ", ".join(oc[:3]) + " and more"
        out.append(f'<a href="/{esc(tour_url)}">On tour in {len(oc) + 1} cities</a>, including {esc(named)}.')
    elif ctx.get("artist_url"):
        out.append(f'<a href="/{esc(ctx["artist_url"])}">More from {esc(ctx["artist"])}</a>.')
    bits = []
    if ctx.get("venue_count", 0) > 1 and ctx.get("venue_url"):
        bits.append(f'<a href="/{esc(ctx["venue_url"])}">{esc(venue)} has {ctx["venue_count"]} shows coming up</a>')
    others = ctx.get("same_week", 0) - 1
    if others > 0:
        bits.append(f'{esc(show.city)} has <a href="/{city_slug}/{cat_slug}/">{others} more {esc(cat_label)} show{"s" if others > 1 else ""} that week</a>')
    if bits:
        out.append(", and ".join(bits) + ".")
    return " ".join(out)


BOILERPLATE = re.compile(r"^Book (?:online )?tickets (?:online )?for .{0,200}? on BookMyShow\b", re.I)  # says nothing about the show


def about_excerpt(text, limit=ABOUT_SHOWN):
    """The start of the ticketing site's description, cut at a sentence (or word) end."""
    text = re.sub(r"\s+", " ", text or "").strip()
    if len(text) <= limit:
        return text
    cut = text[:limit]
    end = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
    return cut[:end + 1] if end > limit * 0.5 else cut.rsplit(" ", 1)[0].rstrip(",;:-– ") + "…"


def show_page(show, related, hubs="", ctx=None):
    cat_slug, cat_head, cat_label = CATEGORIES[show.category]
    city_slug = slug(show.city)
    link, platform = link_for(show.first)
    f = show.first
    dates = "".join(
        f'<li><div><b>{esc(when(e))}</b><span>{esc(venue_short(e))}{", " + esc(e["city"]) if e["city"] != show.city else ""}'
        f'{esc(from_price(e.get("price_from")))}</span>'
        f'<a class="cal" href="{esc(gcal_url(e, f"{SITE}/{show.path}"))}" target="_blank" rel="noopener nofollow">Add to calendar</a></div>'
        + (f'<a class="btn alt" data-ticket="{esc(link_for(e)[1])}" href="{esc(link_for(e)[0])}" target="_blank" rel="noopener nofollow">Tickets on {esc(link_for(e)[1])}</a>' if len(show.events) > 1 else '')
        + '</li>'
        for e in show.events)
    tags = "".join(f'<span class="tag">{esc(t)}</span>' for t in [cat_head] + [GENRE_LABELS.get(g, g.replace("-", " ").title()) for g in show.genres[:3]])
    more = "".join(f'<li>{thumb(r.image)}<div><a class="t" href="/{r.path}">{esc(r.title)}</a>'
                   f'<p>{esc(when(r.first))} · {esc(venue_short(r.first))}</p></div></li>' for r in related)
    price = from_price(show.price)
    aliases = aliases_for(show.title)
    qa = show_faq(show)
    SUMMARY[show.id] = show_summary(show, ctx or {})  # the full version, for the event data
    context = show_context(show, ctx or {})
    body = f"""<p class="crumbs"><a href="/">Home</a> › <a href="/{city_slug}/">{esc(show.city)}</a> › <a href="/{city_slug}/{cat_slug}/">{esc(cat_head)}</a></p>
<article>
{img_tag(show.image, 800, 'class="poster" width="800" height="450" ', esc(show.title), "eager") if show.image else ''}
<h1>{esc(show.title)}</h1>
<p class="meta">{esc(when(f))} · {esc(venue_short(f))}, {esc(show.city)}{esc(price)}{f' · {len(show.events)} dates' if len(show.events) > 1 else ''}</p>
<div class="tags">{tags}</div>
{f'<p class="lead">{context}</p>' if context else hubs}
{f'<p class="src">From the {esc(platform)} listing: {esc(about_excerpt(show.about))}{f""" <a href="{esc(link)}" target="_blank" rel="noopener nofollow">Full details on {esc(platform)}</a>""" if len(show.about) > ABOUT_SHOWN else ""}</p>' if show.about and not BOILERPLATE.match(show.about) else ''}
{f'<p class="upd">Also searched as: {esc(", ".join(aliases))}</p>' if aliases else ''}
{f'<h2>Dates and venues</h2><ul class="dates">{dates}</ul>' if len(show.events) > 1 else ''}
<div class="cta"><a class="btn" data-ticket="{esc(platform)}" href="{esc(link)}" target="_blank" rel="noopener nofollow">Get tickets on {esc(platform)}</a>
<a class="btn alt" href="/?city={esc(city_slug)}&amp;event={esc(f['id'])}">Save it, share it or plan it with friends</a></div>
{f'<p class="upd"><a class="cal" href="{esc(gcal_url(f, f"{SITE}/{show.path}"))}" target="_blank" rel="noopener nofollow">Add to calendar</a></p>' if len(show.events) == 1 else ''}
{faq_details(qa)}
<p class="upd">Something we haven't answered? <a href="/contact.html?show={quote(f'{clip(show.title, 90)} ({SITE}/{show.path})')}&amp;city={quote(show.city)}" rel="nofollow">Ask us about this show</a>.</p>
</article>
{f'<h2>More {esc(cat_label)} in {esc(show.city)}</h2><ul class="list">{more}</ul>' if more else ''}"""
    kind = kind_word(show)
    name = clip(show.title, 44)  # long names are cut so the city and date still fit in a search result title
    in_city = "" if show.city.lower() in show.title.lower() else f" in {show.city}"
    desc = (f"{name}{kind}{in_city}: {venue_short(f)}, {when(f, True)}{price}. Tickets on {platform}. "
            + (f"Also searched as {', '.join(aliases[:2])}. " if aliases else "")
            )
    shown = calm_caps(clip(show.title, 80))
    day = when(f).split(",")[0]
    tail = f"{kind}{'' if 'ticket' in show.title.lower() else ' Tickets'}{in_city}, {day} | gigsnshows"
    title = f"{clip(shown, max(30, 76 - len(tail)))}{tail}"  # "tickets" is in most of what people type to find a show; long names give way to it
    crumbs = breadcrumb_ld([("Home", ""), (show.city, f"{city_slug}/"), (cat_head, f"{city_slug}/{cat_slug}/"), (show.title, show.path)])
    return page(title, clip(desc, 158), show.path, body, image=show.image, ld=[event_ld(show, e) for e in show.events] + [crumbs, faq_ld(qa)], count_city=city_slug)


def listing(shows):
    return "".join(
        f'<li>{thumb(s.image)}<div><a class="t" href="/{s.path}">{esc(s.title)}</a>'
        f'<p>{esc(when(s.first))} · {esc(venue_short(s.first))}{f" · {len(s.events)} dates" if len(s.events) > 1 else ""}'
        f'{esc(from_price(s.price))}</p></div></li>' for s in shows)


def city_page(city, shows, category=None, today=None, other_cities=()):
    today = today or date.today()
    city_slug = slug(city)
    pool = [s for s in shows if category is None or s.category == category]
    pool.sort(key=lambda s: (s.first["date"], s.first.get("time") or ""))
    noun = NOUN[category]
    h1 = f"Gigs, shows and events in {city}" if category is None else f"{SEARCH_NAME[category]} in {city}"
    tonight, week, wk, (a, b) = soon_counts(pool, today)
    lead = f"{len(pool)} upcoming {noun} in {city}, soonest first, from BookMyShow, District and the other ticketing sites and venues."
    if week:
        lead += f" {len(week)} in the next seven days{f', {len(tonight)} of them tonight' if tonight else ''}."
    if wk:
        lead += f" {len(wk)} this weekend ({weekend_label(a, b)})."
    soon = ([f"{len(tonight)} tonight"] if tonight else []) + ([f"{len(week)} this week"] if week else []) + \
           ([f"{len(wk)} this weekend ({a.day}-{b.day} {b:%b})"] if wk else [])
    desc = (f"{SEARCH_NAME[category] if category else 'Concerts, stand-up, theatre and sports'} in {city}: "
            f"{', '.join(soon + [f'{len(pool)} upcoming'])}{from_text(pool)}.")
    for tail in (" Dates, venues and ticket links, updated daily.", " Ticket links, updated daily."):
        if len(desc + tail) <= 158:
            desc += tail
            break
    # The all-shows city page also answers "gigs and shows" searches, which Google localises to the searcher's city.
    what = "Events, gigs & shows" if category is None else SEARCH_NAME[category]
    title_core = f"{what} in {city}{' this week' if week else ''}"
    tail = ": {} upcoming | gigsnshows" if category is None else ": {} upcoming, tickets | gigsnshows"
    title = f"{title_core}{tail.format(len(pool))}" if len(pool) > 1 else f"{title_core} | gigsnshows"
    counts = defaultdict(int)
    for s in shows:
        counts[s.category] += 1
    all_wk = shows_between(shows, a.isoformat(), b.isoformat()) if category is None else []
    cats = f'<a href="/{city_slug}/"{" aria-current=page" if category is None else ""}>All</a>' + "".join(
        f'<a href="/{city_slug}/{cs}/"{" aria-current=page" if category == k else ""}>{esc(ch)} ({counts[k]})</a>'
        for k, (cs, ch, cl) in CATEGORIES.items() if counts[k])
    if category is None and all_wk:
        cats += f'<a href="/{city_slug}/this-weekend/">This weekend ({len(all_wk)})</a>'
    if category is None:
        for okey, o in OCCASIONS.items():
            if today.isoformat() <= o["window"][1] and len(occasion_shows(shows, okey)) >= MIN_OCCASION_SHOWS:
                cats += f'<a href="/{city_slug}/{okey}/">{o["name"]} ({len(occasion_shows(shows, okey))})</a>'
        for w, (off, _, lab, _) in DAYS.items():
            d = (today + timedelta(days=off)).isoformat()
            n = len(shows_between(shows, d, d))
            if n:
                cats += f'<a href="/{city_slug}/{w}/">{lab} ({n})</a>'
    this_m = today.replace(day=1)
    for m in (this_m, (this_m + timedelta(days=32)).replace(day=1)):   # the month pages, where there are enough shows
        n = len(month_shows(pool, m, today))
        if n >= MIN_MONTH_SHOWS:
            cats += f'<a href="/{city_slug}/{CATEGORIES[category][0] + "/" if category else ""}{month_slug(m)}/">{m:%B} ({n})</a>'
    shown = pool[:MAX_ON_CITY_PAGE]
    path = f"{city_slug}/" + (f"{CATEGORIES[category][0]}/" if category else "")
    qa = faq_for(city, pool, today, category)
    others = "".join(f'<li><a href="/{slug(c)}/">{esc(c)}</a></li>' for c in other_cities)
    trail = [("Home", ""), (city, f"{city_slug}/")] + ([(CATEGORIES[category][1], path)] if category else [])
    body = f"""<p class="crumbs"><a href="/">Home</a> › {('<a href="/' + city_slug + '/">' + esc(city) + '</a> › ' + esc(CATEGORIES[category][1])) if category else esc(city)}</p>
<h1>{esc(h1)}</h1><p class="lead">{esc(lead)}</p>
<p class="upd">Updated {today.day} {today:%B %Y}. Dates and prices are refreshed several times a day.</p>
<div class="cats">{cats}</div>
{week_split(shown, today, noun, city)}
{f'<p class="lead">Showing the next {MAX_ON_CITY_PAGE} of {len(pool)}. <a href="/?city={esc(city_slug)}">See them all on gigsnshows</a>.</p>' if len(pool) > len(shown) else ''}
<div class="cta"><a class="btn" href="/?city={esc(city_slug)}{'&amp;tab=' + category if category else ''}">Open {esc(city)} on gigsnshows</a></div>
{faq_html(qa, f"Questions about {noun} in {city}")}
{f'<h2>Other cities</h2><ul class="more">{others}</ul>' if others else ''}"""
    ld = [{"@context": "https://schema.org", "@type": "ItemList", "name": h1,
           "itemListElement": [{"@type": "ListItem", "position": i + 1, "url": f"{SITE}/{s.path}", "name": s.title} for i, s in enumerate(shown[:50])]},
          breadcrumb_ld(trail)]
    if faq_ld(qa):
        ld.append(faq_ld(qa))
    return path, page(title, clip(desc, 158), path, body, ld=ld)


def week_split(shown, today, noun, city):
    """The list under two headings, 'This week' and 'Later', so the page says plainly what is on in the next seven days."""
    end = (today + timedelta(days=6)).isoformat()
    now = [s for s in shown if s.first["date"] <= end]
    later = shown[len(now):]
    if not now or not later:
        return f'<ul class="list">{listing(shown)}</ul>'
    return (f'<h2>This week in {esc(city)}: {len(now)} {esc(noun if len(now) != 1 else noun.rstrip("s"))}</h2><ul class="list">{listing(now)}</ul>'
            f'<h2>Coming up later</h2><ul class="list">{listing(later)}</ul>')


def weekend_page(city, shows, today, other_cities=()):
    """/<city>/this-weekend/ : Friday to Sunday. None when nothing is listed (the page then disappears)."""
    city_slug = slug(city)
    a, b = weekend_window(today)
    pool = shows_between(shows, a.isoformat(), b.isoformat())
    if not pool:
        return None
    path = f"{city_slug}/this-weekend/"
    span = weekend_label(a, b)
    h1 = f"Things to do in {city} this weekend"
    lead = f"{len(pool)} live {'show' if len(pool) == 1 else 'shows'} in {city} from {span}: concerts, stand-up, theatre and sports, soonest first."
    counts = Counter(s.category for s in pool)
    kinds = human_list([f"{counts[k]} {CATEGORIES[k][2]}" for k in CATEGORIES if counts[k]])
    prices = sorted(s.price for s in pool if s.price)
    qa = [(f"What is on in {city} this weekend?",
           f"{len(pool)} {'show is' if len(pool) == 1 else 'shows are'} listed for {span} in {city} ({kinds}), including {human_list([clip(s.title, 60) for s in pool[:3]])}.")]
    if len(prices) >= 3:
        qa.append((f"How much do tickets cost this weekend in {city}?",
                   f"Of the {len(prices)} listed with a price, tickets start from {rupees(prices[0])}, and half start at {rupees(prices[len(prices) // 2])} or less (\"from\" prices; the final price depends on the ticket type)."))
    others = "".join(f'<li><a href="/{slug(c)}/this-weekend/">{esc(c)}</a></li>' for c in other_cities)
    body = f"""<p class="crumbs"><a href="/">Home</a> › <a href="/{city_slug}/">{esc(city)}</a> › This weekend</p>
<h1>{esc(h1)}</h1><p class="lead">{esc(lead)}</p>
<p class="upd">{esc(span)} · Updated {today.day} {today:%B %Y}</p>
<ul class="list">{listing(pool[:200])}</ul>
<div class="cta"><a class="btn" href="/{city_slug}/">All upcoming shows in {esc(city)}</a><a class="btn alt" href="/?city={esc(city_slug)}&amp;when=weekend">Open on gigsnshows</a></div>
{faq_html(qa, f"This weekend in {city}")}
{f'<h2>This weekend in other cities</h2><ul class="more">{others}</ul>' if others else ''}"""
    ld = [{"@context": "https://schema.org", "@type": "ItemList", "name": f"{h1} ({span})",
           "itemListElement": [{"@type": "ListItem", "position": i + 1, "url": f"{SITE}/{s.path}", "name": s.title} for i, s in enumerate(pool[:50])]},
          breadcrumb_ld([("Home", ""), (city, f"{city_slug}/"), ("This weekend", path)]), faq_ld(qa)]
    desc = f"{kinds_text(pool).capitalize()} in {city} this weekend, {span}{from_text(pool)}. Including {human_list([clip(s.title, 40) for s in pool[:2]])}."
    n_word = f"{len(pool)} things" if len(pool) > 1 else "Things"
    return path, page(f"{n_word} to do in {city} this weekend ({a.day}-{b.day} {b:%b}) | gigsnshows", clip(desc, 158), path, body, ld=ld)


# ---------- month pages: /<city>/december-2026/ and /<city>/stand-up/december-2026/ ----------
# Pages that answer "concerts in Mumbai in December" and stay useful all month, unlike a show page that is gone in days:
# the kind of page Google and ChatGPT keep sending people to. This month and next; a past month's page stays a month as
# a pointer to the current one (noindex), so links to it don't break.
MIN_MONTH_SHOWS = 5


def month_slug(m):
    return f"{m:%B}-{m.year}".lower()


def month_shows(pool, m, today):
    """Shows with a date in month m (from today on), each placed by its first date in that month."""
    nxt = (m.replace(day=28) + timedelta(days=4)).replace(day=1)
    a = max(m, today).isoformat()
    return shows_between(pool, a, (nxt - timedelta(days=1)).isoformat())


def _trend_scores():
    """What people on the site are opening and booking (data/trending.json, by show name and city), for highlights."""
    try:
        t = json.loads((Path(__file__).resolve().parent.parent / "data" / "trending.json").read_text())
        return t.get("shows") or {}
    except (OSError, ValueError):
        return {}


def _sig(x):
    key = re.sub(r"[^a-z0-9]", "", re.sub(r"\|.*$", "", x.title.lower()))
    h = 0x811C9DC5
    for ch in f"{key}|{x.city}":
        h = ((h ^ ord(ch)) * 0x01000193) & 0xFFFFFFFF
    return f"{h:08x}"


def month_highlights(pool, m, n=3):
    """The shows worth naming first: what people here are tapping, then named artists, then bigger-ticket shows,
    never the weekly open mics that merely have the most dates."""
    trend = _trend_scores()
    def score(x):
        dates = len([e for e in x.events if e["date"][:7] == m.isoformat()[:7]])
        return (trend.get(_sig(x), 0), x.id in ARTIST_PAGE or x.id in PERFORMER, bool(x.image), min(x.price or 0, 5000), -dates)
    out, seen = [], set()
    for x in sorted(pool, key=score, reverse=True):
        k = re.sub(r"[^a-z0-9]", "", x.title.lower())[:14]   # "Standing Up by Kunal Kamra" and its "(Last Few Shows)" are one
        if k not in seen:
            seen.add(k)
            out.append(x)
        if len(out) == n:
            break
    return out


def month_weeks(pool, m, today):
    """The month's list under one heading per week (Monday to Sunday), so a reader can jump to a weekend."""
    out, start = [], max(m, today)
    nxt = (m.replace(day=28) + timedelta(days=4)).replace(day=1)
    while start < nxt:
        end = min(start + timedelta(days=6 - start.weekday()), nxt - timedelta(days=1))
        week = shows_between(pool, start.isoformat(), end.isoformat())
        seen = set()
        week = [x for x in week if not (x.id in seen or seen.add(x.id))]
        if week:
            label = f"{start.day} {start:%b}" + (f" to {end.day} {end:%b}" if end != start else "")
            out.append((label, week))
        start = end + timedelta(days=1)
    return out


def month_page(city, shows, today, m, category=None, other_cities=()):
    """None when fewer than MIN_MONTH_SHOWS are listed for that month (and kind)."""
    city_slug = slug(city)
    base = [s for s in shows if category is None or s.category == category]
    pool = month_shows(base, m, today)
    if len(pool) < MIN_MONTH_SHOWS:
        return None
    month = f"{m:%B} {m.year}"
    cat_path = f"{CATEGORIES[category][0]}/" if category else ""
    path = f"{city_slug}/{cat_path}{month_slug(m)}/"
    what = SEARCH_NAME[category] if category else "Things to do"
    h1 = f"{what} in {city}, {month}" if category else f"Things to do in {city} in {month}: concerts, comedy, theatre and sports"
    counts = Counter(x.category for x in pool)
    kinds = human_list([f"{counts[k]} {CATEGORIES[k][2]}" for k in CATEGORIES if counts[k]])
    prices = sorted(x.price for x in pool if x.price)
    venues = Counter(venue_short(x.first) for x in pool).most_common(4)
    weeks = month_weeks(base, m, today)
    busiest = max(weeks, key=lambda w: len(w[1])) if weeks else None
    picks = month_highlights(pool, m)
    lead = (f"{len(pool)} {NOUN[category] if category else 'live shows'} in {city} in {month}"
            + (f" ({kinds})" if category is None else "") + f", from BookMyShow, District and the other ticketing sites and venues"
            + (f", with tickets from {rupees(prices[0])}" if prices else "") + ". "
            + f"Including {human_list([clip(x.title, 50) for x in picks])}.")
    qa = [(f"What's on in {city} in {month}?",
           f"{len(pool)} {NOUN[category] if category else 'live shows'} are listed for {month} in {city}"
           + (f" ({kinds})" if category is None else "") + f", including {human_list([clip(x.title, 60) for x in picks])}.")]
    if busiest and len(weeks) > 1:
        qa.append((f"Which is the busiest week in {city} in {month}?",
                   f"{busiest[0]}, with {len(busiest[1])} {'show' if len(busiest[1]) == 1 else 'shows'} listed."))
    if venues:
        qa.append((f"Where are the most shows in {city} in {month}?",
                   human_list([venue_item(v, n) for v, n in venues]) + "."))
    if len(prices) >= 3:
        qa.append((f"How much do tickets cost in {city} in {month}?",
                   f"Of the {len(prices)} listed with a price, tickets start from {rupees(prices[0])}, and half start at {rupees(prices[len(prices) // 2])} or less (\"from\" prices; the final price depends on the ticket type)."))
    sections = "".join(f'<h2>{esc(label)}</h2><ul class="list">{listing(ws[:120])}</ul>' for label, ws in weeks)
    others = "".join(f'<li><a href="/{slug(c)}/{cat_path}{month_slug(m)}/">{esc(c)}</a></li>' for c in other_cities)
    kinds_links = "" if category else "".join(
        f'<a href="/{city_slug}/{CATEGORIES[k][0]}/{month_slug(m)}/">{esc(CATEGORIES[k][1])} ({counts[k]})</a>'
        for k in CATEGORIES if counts[k] >= MIN_MONTH_SHOWS)
    trail = [("Home", ""), (city, f"{city_slug}/")] + ([(CATEGORIES[category][1], f"{city_slug}/{cat_path}")] if category else []) + [(month, path)]
    crumbs = " › ".join(f'<a href="/{t[1]}">{esc(t[0])}</a>' for t in trail[:-1]) + f" › {esc(month)}"
    body = f"""<p class="crumbs">{crumbs}</p>
<h1>{esc(h1)}</h1><p class="lead">{esc(lead)}</p>
<p class="upd">Updated {today.day} {today:%B %Y}. Dates and prices are refreshed several times a day.</p>
{f'<div class="cats">{kinds_links}</div>' if kinds_links else ''}
{sections}
<div class="cta"><a class="btn" href="/{city_slug}/{cat_path}">All upcoming {esc(NOUN[category] if category else 'shows')} in {esc(city)}</a><a class="btn alt" href="/?city={esc(city_slug)}{'&amp;tab=' + category if category else ''}">Open on gigsnshows</a></div>
{faq_html(qa, f"{month} in {city}")}
{f'<h2>{esc(month)} in other cities</h2><ul class="more">{others}</ul>' if others else ''}"""
    ld = [{"@context": "https://schema.org", "@type": "ItemList", "name": h1,
           "itemListElement": [{"@type": "ListItem", "position": i + 1, "url": f"{SITE}/{x.path}", "name": x.title} for i, x in enumerate(pool[:50])]},
          breadcrumb_ld(trail), faq_ld(qa)]
    desc = (f"{len(pool)} {NOUN[category] if category else 'concerts, comedy, plays and sports events'} in {city} in {month}{from_text(pool)}, "
            f"week by week with dates, venues and ticket links. Including {human_list([clip(x.title, 36) for x in picks[:2]])}.")
    title = f"{what} in {city}, {month}: {len(pool)} shows, dates & tickets | gigsnshows"
    return path, page(title, clip(desc, 158), path, body, ld=ld)


def month_gone_page(city, m, now_m, category=None):
    """A past month's address: says it's over and points to this month (noindex, kept a month)."""
    city_slug = slug(city)
    cat_path = f"{CATEGORIES[category][0]}/" if category else ""
    path = f"{city_slug}/{cat_path}{month_slug(m)}/"
    to = f"{city_slug}/{cat_path}{month_slug(now_m)}/"
    month, now = f"{m:%B} {m.year}", f"{now_m:%B} {now_m.year}"
    body = f"""<p class="crumbs"><a href="/">Home</a> › <a href="/{city_slug}/">{esc(city)}</a> › {esc(month)}</p>
<h1>{esc(month)} in {esc(city)} is over</h1>
<p class="lead">See <a href="/{to}">what's on in {esc(city)} in {esc(now)}</a>, or <a href="/{city_slug}/">everything coming up in {esc(city)}</a>.</p>"""
    return path, page(f"{month} in {city} | gigsnshows", f"{month} in {city} is over: see what's on in {now}.", path, body, noindex=True)


DAYS = {"today": (0, "today", "Today", "tonight"), "tomorrow": (1, "tomorrow", "Tomorrow", "tomorrow")}


def day_page(city, shows, today, which, other_cities=()):
    """/<city>/today/ and /<city>/tomorrow/ : shows on that one day. None when nothing is listed (the page then disappears)."""
    offset, word, label, app_when = DAYS[which]
    city_slug = slug(city)
    day = today + timedelta(days=offset)
    iso = day.isoformat()
    pool = shows_between(shows, iso, iso)
    if not pool:
        return None
    path = f"{city_slug}/{which}/"
    span = f"{day:%A} {day.day} {day:%B}"
    h1 = f"Things to do in {city} {'today and tonight' if which == 'today' else word}"
    lead = f"{len(pool)} live {'show' if len(pool) == 1 else 'shows'} in {city} {word}, {span}: concerts, stand-up, theatre and sports, earliest first."
    counts = Counter(s.category for s in pool)
    kinds = human_list([f"{counts[k]} {CATEGORIES[k][2]}" for k in CATEGORIES if counts[k]])
    prices = sorted(s.price for s in pool if s.price)
    qa = [(f"What is on in {city} {word}?",
           f"{len(pool)} {'show is' if len(pool) == 1 else 'shows are'} listed for {span} in {city} ({kinds}), including {human_list([clip(s.title, 60) for s in pool[:3]])}.")]
    if len(prices) >= 3:
        qa.append((f"How much do tickets cost {word} in {city}?",
                   f"Of the {len(prices)} listed with a price, tickets start from {rupees(prices[0])}, and half start at {rupees(prices[len(prices) // 2])} or less (\"from\" prices; the final price depends on the ticket type)."))
    other_day = "tomorrow" if which == "today" else "today"
    others = "".join(f'<li><a href="/{slug(c)}/{which}/">{esc(c)}</a></li>' for c in other_cities)
    body = f"""<p class="crumbs"><a href="/">Home</a> › <a href="/{city_slug}/">{esc(city)}</a> › {label}</p>
<h1>{esc(h1)}</h1><p class="lead">{esc(lead)}</p>
<p class="upd">{esc(span)} · Updated {today.day} {today:%B %Y}</p>
<ul class="list">{listing(pool[:200])}</ul>
<div class="cta"><a class="btn" href="/{city_slug}/">All upcoming shows in {esc(city)}</a><a class="btn alt" href="/?city={esc(city_slug)}&amp;when={app_when}">Open on gigsnshows</a></div>
{faq_html(qa, f"{label} in {city}")}
{f'<h2>{label} in other cities</h2><ul class="more">{others}</ul>' if others else ''}"""
    ld = [{"@context": "https://schema.org", "@type": "ItemList", "name": f"{h1} ({span})",
           "itemListElement": [{"@type": "ListItem", "position": i + 1, "url": f"{SITE}/{s.path}", "name": s.title} for i, s in enumerate(pool[:50])]},
          breadcrumb_ld([("Home", ""), (city, f"{city_slug}/"), (label, path)]), faq_ld(qa)]
    when_words = "tonight" if which == "today" else "tomorrow"
    desc = f"{kinds_text(pool).capitalize()} in {city} {when_words}, {span}{from_text(pool)}. Including {human_list([clip(s.title, 40) for s in pool[:2]])}."
    head = f"Events in {city} tonight and today" if which == "today" else f"Events in {city} tomorrow"
    return path, page(f"{head} ({day.day} {day:%b}): {len(pool)} {'show' if len(pool) == 1 else 'shows'} | gigsnshows", clip(desc, 158), path, body, ld=ld)


# Pages for the whole country that answer "what's on" without a city: /tonight/, /this-weekend/, /trending/,
# /just-announced/. Google shows one link for everyone (they are the home page's natural sitelinks), so each page lists
# the biggest cities in sections and, in the visitor's browser, moves the city they last picked on the site to the top.
NATION = {
    "tonight": ("Tonight", "What's on tonight across India", "today/"),
    "this-weekend": ("This weekend", "Things to do this weekend across India", "this-weekend/"),
    "trending": ("Trending", "Trending shows across India", ""),
    "just-announced": ("Just announced", "Just announced: new shows across India", ""),
}
NATION_CITIES, NATION_PER_CITY, NEW_DAYS = 16, 6, 3
MINE_JS = """<script>
(function () {
  var c = ""; try { c = localStorage.getItem("whatsOn.city") || ""; } catch (e) {}
  if (!c) return;
  var s = document.querySelector('section.ncity[data-city="' + (window.CSS && CSS.escape ? CSS.escape(c) : c) + '"]'), at = document.getElementById("ncities");
  if (!s || !at) return;
  at.insertBefore(s, at.firstChild);
  var tag = document.createElement("span"); tag.className = "mine"; tag.textContent = "Your city";
  s.querySelector("h2").appendChild(tag);
})();
</script>"""


SEEN = {}            # "<city>|<show key>" -> the day the show was first listed (data/seen_shows.json)
SEEN_FILE = "data/seen_shows.json"


def show_seen_key(s):
    return f"{s.city}|{show_key(s.title)}"


def update_seen(root, shows, today):
    """When each show first appeared, kept apart from events.json, whose first_seen restarts when a source misses a
    run or changes its ids, so "just announced" lists shows that really are new. Started from what is listed now, all
    counted as older than the "just announced" window; shows gone for over a year are forgotten."""
    global SEEN
    f = Path(root) / SEEN_FILE
    try:
        seen = json.loads(f.read_text())
    except (OSError, ValueError):
        seen = None
    t = today.isoformat()
    if seen is None:
        cap = (today - timedelta(days=NEW_DAYS + 1)).isoformat()
        seen = {}
        for s in shows:
            seen[show_seen_key(s)] = min([cap] + [e.get("first_seen") or cap for e in s.events])
    for s in shows:
        seen.setdefault(show_seen_key(s), t)
    live = {show_seen_key(s) for s in shows}
    old = (today - timedelta(days=400)).isoformat()
    seen = {k: v for k, v in seen.items() if k in live or v >= old}
    try:
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(seen, ensure_ascii=False, sort_keys=True, separators=(",", ":")))
    except OSError:
        pass
    SEEN = seen


def nation_pool(kind, shows, today):
    if kind == "tonight":
        d = today.isoformat()
        return shows_between(shows, d, d)
    if kind == "this-weekend":
        a, b = weekend_window(today)
        return shows_between(shows, a.isoformat(), b.isoformat())
    if kind == "trending":
        trend = _trend_scores()
        live = [s for s in shows if trend.get(_sig(s), 0) > 0]
        return sorted(live, key=lambda s: -trend.get(_sig(s), 0))
    since = (today - timedelta(days=NEW_DAYS)).isoformat()
    fresh = [s for s in shows if SEEN.get(show_seen_key(s), "0") >= since]
    return sorted(fresh, key=lambda s: (SEEN.get(show_seen_key(s), ""), s.first["date"]), reverse=True)


def nation_page(kind, shows, ranked, today):
    """/<kind>/ : the biggest cities' shows for tonight, this weekend, trending or just announced. None when fewer than
    two cities have any."""
    label, h1, city_tail = NATION[kind]
    pool = nation_pool(kind, shows, today)
    by = defaultdict(list)
    for s in pool:
        by[s.city].append(s)
    cities = [c for c in ranked if c != "Unknown" and by.get(c)][:NATION_CITIES]
    if len(cities) < 2:
        return None
    path = f"{kind}/"
    n = sum(len(by[c]) for c in cities)
    when_txt = {"tonight": f"tonight, {today:%A} {today.day} {today:%B}",
                "this-weekend": f"this weekend ({weekend_label(*weekend_window(today))})",
                "trending": "most opened and booked on gigsnshows this week",
                "just-announced": f"added in the last {NEW_DAYS} days"}[kind]
    lead = f"{n} shows {when_txt}, in {len(cities)} cities: concerts, stand-up, theatre and sports. Pick your city on gigsnshows and it comes first here."
    if kind in ("trending", "just-announced"):
        lead = f"{n} shows {when_txt}, in {len(cities)} cities. Pick your city on gigsnshows and it comes first here."
    sections = "".join(
        f'<section class="ncity" data-city="{esc(c)}" id="{slug(c)}"><h2>{esc(c)} <small>({len(by[c])})</small></h2>'
        f'<ul class="list">{listing(by[c][:NATION_PER_CITY])}</ul>'
        f'<p><a href="/{slug(c)}/{city_tail}">All {esc(label.lower())} in {esc(c)} →</a></p></section>' for c in cities)
    others = "".join(f'<li><a href="/{k}/">{esc(v[0])}</a></li>' for k, v in NATION.items() if k != kind)
    body = f"""<p class="crumbs"><a href="/">Home</a> › {esc(label)}</p>
<h1>{esc(h1)}</h1><p class="lead">{esc(lead)}</p>
<p class="upd">Updated {today.day} {today:%B %Y}. Listings are refreshed several times a day.</p>
<div id="ncities">{sections}</div>
<h2>More on gigsnshows</h2><ul class="more">{others}<li><a href="/cities/">All cities</a></li></ul>
{MINE_JS}"""
    top = [s for c in cities for s in by[c][:3]][:50]
    ld = [{"@context": "https://schema.org", "@type": "ItemList", "name": h1,
           "itemListElement": [{"@type": "ListItem", "position": i + 1, "url": f"{SITE}/{s.path}", "name": s.title} for i, s in enumerate(top)]},
          breadcrumb_ld([("Home", ""), (label, path)])]
    title = {"tonight": f"What's on tonight in India ({today.day} {today:%b}): {n} shows by city | gigsnshows",
             "this-weekend": f"Things to do this weekend in India: {n} shows by city | gigsnshows",
             "trending": f"Trending shows in India this week, by city | gigsnshows",
             "just-announced": f"Just announced: {n} new shows in India by city | gigsnshows"}[kind]
    desc = f"{label} on gigsnshows: {human_list([f'{c} ({len(by[c])})' for c in cities[:4]])} and more. Dates, venues and ticket links."
    return path, page(title, clip(desc, 158), path, body, ld=ld)


# Satellite towns of a metro. The data files them under the metro (cities.py: Gurgaon -> Delhi), so show pages stay
# at /delhi/...; these extra pages let people searching "events in Gurugram" land on a page about just that town.
AREAS = {
    "Greater Noida": ("Delhi", ["greater noida"]),
    "Noida": ("Delhi", ["noida"]),
    "Gurugram": ("Delhi", ["gurugram", "gurgaon", "cyberhub", "cyber hub"]),
    "Ghaziabad": ("Delhi", ["ghaziabad"]),
    "Faridabad": ("Delhi", ["faridabad"]),
}
MIN_AREA_SHOWS = 3


def area_of(show):
    text = " ".join(str(show.first.get(k) or "") for k in ("venue", "city_text")).lower()
    for area, (_, words) in AREAS.items():  # order matters: Greater Noida before Noida
        if any(w in text for w in words):
            return area
    return None


def area_page(area, shows, today):
    """/<town>/ for a satellite town: its shows only. None when too few are listed (thin pages are not worth indexing)."""
    metro = AREAS[area][0]
    pool = [s for s in shows if s.city == metro and area_of(s) == area]
    pool.sort(key=lambda s: (s.first["date"], s.first.get("time") or ""))
    if len(pool) < MIN_AREA_SHOWS:
        return None
    area_slug = slug(area)
    metro_slug = slug(metro)
    path = f"{area_slug}/"
    h1 = f"Live shows in {area}"
    wk_a, wk_b = weekend_window(today)
    wk = shows_between(pool, wk_a.isoformat(), wk_b.isoformat())
    lead = f"{len(pool)} upcoming live shows in {area} ({metro} NCR), soonest first: concerts, stand-up, theatre and sports."
    if wk:
        lead += f" {len(wk)} this weekend ({weekend_label(wk_a, wk_b)})."
    counts = Counter(s.category for s in pool)
    kinds = human_list([f"{counts[k]} {CATEGORIES[k][2]}" for k in CATEGORIES if counts[k]])
    venues = Counter(venue_short(s.first) for s in pool if venue_short(s.first) and "announced" not in venue_short(s.first).lower()).most_common(4)
    prices = sorted(s.price for s in pool if s.price)
    qa = [(f"What shows are on in {area}?",
           f"{len(pool)} upcoming shows are listed in {area} ({kinds}). The next ones are {human_list([next_item(s) for s in pool[:3]])}.")]
    if wk:
        qa.append((f"What is on in {area} this weekend?",
                   f"{len(wk)} {'is' if len(wk) == 1 else 'are'} listed for {weekend_label(wk_a, wk_b)}, including {human_list([clip(s.title, 60) for s in wk[:3]])}."))
    if len(venues) >= 2 and venues[0][1] >= 2:
        qa.append((f"Which venues in {area} have shows?",
                   f"The busiest right now are {human_list([venue_item(v, n) for v, n in venues if n >= 2])}."))
    if len(prices) >= 3:
        qa.append((f"How much do tickets in {area} cost?",
                   f"Of the {len(prices)} listed with a price, tickets start from {rupees(prices[0])}, and half start at {rupees(prices[len(prices) // 2])} or less (\"from\" prices; the final price depends on the ticket type)."))
    shown = pool[:MAX_ON_CITY_PAGE]
    body = f"""<p class="crumbs"><a href="/">Home</a> › <a href="/{metro_slug}/">{esc(metro)}</a> › {esc(area)}</p>
<h1>{esc(h1)}</h1><p class="lead">{esc(lead)}</p>
<p class="upd">Updated {today.day} {today:%B %Y}. Dates and prices are refreshed several times a day.</p>
<ul class="list">{listing(shown)}</ul>
<div class="cta"><a class="btn" href="/{metro_slug}/">All shows in {esc(metro)} NCR</a><a class="btn alt" href="/?city={esc(metro_slug)}">Open on gigsnshows</a></div>
{faq_html(qa, f"Questions about shows in {area}")}"""
    ld = [{"@context": "https://schema.org", "@type": "ItemList", "name": h1,
           "itemListElement": [{"@type": "ListItem", "position": i + 1, "url": f"{SITE}/{s.path}", "name": s.title} for i, s in enumerate(shown[:50])]},
          breadcrumb_ld([("Home", ""), (metro, f"{metro_slug}/"), (area, path)]), faq_ld(qa)]
    return path, page(f"{h1}: concerts, comedy, theatre | gigsnshows", clip(lead, 158), path, body, ld=ld)


# Occasion pages: /<city>/halloween/ etc. A show counts when it falls in the window AND (its title or description
# mentions the occasion, or it is on the anchor date for date-anchored occasions like New Year's Eve).
# Update the windows once a year (Diwali moves). Pages vanish by themselves when nothing matches or the window is over.
OCCASIONS = {
    "halloween": {"name": "Halloween", "window": ("2026-10-24", "2026-11-01"), "anchor": None,
                  "words": r"hallowe|spooky|haunted|ghost night|costume party", "date_label": "Halloween weekend"},
    "diwali": {"name": "Diwali", "window": ("2026-11-02", "2026-11-15"), "anchor": None,
               "words": r"diwali|deepavali|dipawali|dhanteras|bhai dooj|bhaubeej|laxmi puja", "date_label": "Diwali 2026 (8 November)"},
    "new-years-eve": {"name": "New Year's Eve", "window": ("2026-12-26", "2027-01-01"), "anchor": "2026-12-31",
                      "words": r"new year|nye\b|\b31st\b|year end|year-end", "date_label": "New Year's Eve 2026"},
    "christmas": {"name": "Christmas", "window": ("2026-12-18", "2026-12-26"), "anchor": "2026-12-24",
                  "words": r"christmas|xmas|x-mas|santa\b|carol", "date_label": "Christmas 2026"},
    "valentines-day": {"name": "Valentine's Day", "window": ("2027-02-08", "2027-02-15"), "anchor": None,
                       "words": r"valentine|date night|couples? night|love songs", "date_label": "Valentine's Day 2027 (14 February)"},
    "holi": {"name": "Holi", "window": ("2027-02-25", "2027-03-04"), "anchor": None,
             "words": r"\bholi\b|rangotsav|rang barse|colou?rs? (?:festival|party|carnival)", "date_label": "Holi 2027 (3 March)"},
}
MIN_OCCASION_SHOWS = 3


def occasion_shows(shows, key):
    o = OCCASIONS[key]
    a, b = o["window"]
    rx = re.compile(o["words"])
    out = []
    for s in shows:
        days = [e["date"] for e in s.events if a <= e["date"] <= b]
        if not days:
            continue
        if rx.search((s.title + " " + s.about).lower()) or (o["anchor"] and o["anchor"] in days):
            out.append(s)
    return sorted(out, key=lambda s: (min(e["date"] for e in s.events if a <= e["date"] <= b), s.first.get("time") or ""))


def occasion_page(city, shows, today, key, other_cities=(), hub=False):
    """/<city>/<occasion>/ . None when too few shows match or the occasion is over."""
    o = OCCASIONS[key]
    if today.isoformat() > o["window"][1]:
        return None
    pool = occasion_shows(shows, key)
    if len(pool) < MIN_OCCASION_SHOWS:
        return None
    city_slug = slug(city)
    path = f"{city_slug}/{key}/"
    name = o["name"]
    h1 = f"{name} events in {city}"
    lead = f"{len(pool)} {name} shows and events in {city}, {o['date_label']}: concerts, parties, stand-up and more, soonest first."
    counts = Counter(s.category for s in pool)
    kinds = human_list([f"{counts[k]} {CATEGORIES[k][2]}" for k in CATEGORIES if counts[k]])
    prices = sorted(s.price for s in pool if s.price)
    qa = [(f"What {name} events are on in {city}?",
           f"{len(pool)} {name} {'event is' if len(pool) == 1 else 'events are'} listed in {city} ({kinds}), including {human_list([clip(s.title, 60) for s in pool[:3]])}.")]
    if len(prices) >= 3:
        qa.append((f"How much do {name} event tickets cost in {city}?",
                   f"Of the {len(prices)} listed with a price, tickets start from {rupees(prices[0])}, and half start at {rupees(prices[len(prices) // 2])} or less (\"from\" prices; the final price depends on the ticket type)."))
    others = "".join(f'<li><a href="/{slug(c)}/{key}/">{esc(c)}</a></li>' for c in other_cities)
    body = f"""<p class="crumbs"><a href="/">Home</a> › <a href="/{city_slug}/">{esc(city)}</a> › {esc(name)}</p>
<h1>{esc(h1)}</h1><p class="lead">{esc(lead)}</p>
<p class="upd">Updated {today.day} {today:%B %Y}. Dates and prices are refreshed several times a day.</p>
<ul class="list">{listing(pool[:200])}</ul>
<div class="cta"><a class="btn" href="/{city_slug}/">All upcoming shows in {esc(city)}</a><a class="btn alt" href="/?city={esc(city_slug)}">Open on gigsnshows</a>{f'<a class="btn alt" href="/{key}/">{esc(name)} across India</a>' if hub else ''}</div>
{faq_html(qa, f"{name} in {city}")}
{f'<h2>{esc(name)} in other cities</h2><ul class="more">{others}</ul>' if others else ''}"""
    ld = [{"@context": "https://schema.org", "@type": "ItemList", "name": h1,
           "itemListElement": [{"@type": "ListItem", "position": i + 1, "url": f"{SITE}/{s.path}", "name": s.title} for i, s in enumerate(pool[:50])]},
          breadcrumb_ld([("Home", ""), (city, f"{city_slug}/"), (name, path)]), faq_ld(qa)]
    return path, page(f"{h1} | gigsnshows", clip(lead, 158), path, body, ld=ld)


def occasion_hub(key, shows, by_city, cities, today):
    """/<occasion>/ : the occasion across India, for searches that name no city ("halloween 2026", "diwali events"). None when
    fewer than two cities have an occasion page of their own, or the occasion is over."""
    o = OCCASIONS[key]
    if today.isoformat() > o["window"][1] or len(cities) < 2:
        return None
    pool = occasion_shows(shows, key)
    name, path = o["name"], f"{key}/"
    counts = [(c, len(occasion_shows(by_city[c], key))) for c in cities]
    counts.sort(key=lambda x: (-x[1], x[0]))
    h1 = f"{name} events in India"
    lead = f"{len(pool)} {name} shows and events across {len(counts)} cities, {o['date_label']}: concerts, parties, stand-up and more."
    top = human_list([c for c, _ in counts[:3]])
    qa = [(f"Where are the most {name} events in India?",
           f"{top} have the most listed {name} events right now; {len(pool)} are listed across {len(counts)} cities in all.")]
    city_links = "".join(f'<li><a href="/{slug(c)}/{key}/">{esc(c)} ({n})</a></li>' for c, n in counts)
    body = f"""<p class="crumbs"><a href="/">Home</a> › {esc(name)}</p>
<h1>{esc(h1)}</h1><p class="lead">{esc(lead)}</p>
<p class="upd">Updated {today.day} {today:%B %Y}. Dates and prices are refreshed several times a day.</p>
<h2>{esc(name)} events by city</h2><ul class="more">{city_links}</ul>
<h2>Happening soonest</h2><ul class="list">{listing(pool[:40])}</ul>
<div class="cta"><a class="btn" href="/cities/">All cities</a><a class="btn alt" href="/">Open on gigsnshows</a></div>
{faq_html(qa, f"{name} in India")}"""
    ld = [{"@context": "https://schema.org", "@type": "ItemList", "name": h1,
           "itemListElement": [{"@type": "ListItem", "position": i + 1, "url": f"{SITE}/{s.path}", "name": s.title} for i, s in enumerate(pool[:50])]},
          breadcrumb_ld([("Home", ""), (name, path)]), faq_ld(qa)]
    return path, page(f"{h1} | gigsnshows", clip(lead, 158), path, body, ld=ld)


MIN_VENUE_SHOWS = 3
MIN_TOUR_CITIES = 3


def venue_groups(shows):
    """(city, venue) -> its shows, for venues with enough shows to be worth a page of their own."""
    g = defaultdict(list)
    for s in shows:
        v = venue_short(s.first)
        if s.city != "Unknown" and v and "announced" not in v.lower() and len(slug(v)) >= 3:
            g[(s.city, v)].append(s)
    return {k: sorted(v, key=lambda s: (s.first["date"], s.first.get("time") or "")) for k, v in g.items() if len(v) >= MIN_VENUE_SHOWS}


def venue_path(city, venue):
    return f"{slug(city)}/venue/{slug(venue)}/"


def venue_page(city, venue, pool, today):
    """/<city>/venue/<venue>/ : everything coming up at one venue. A page that lasts longer than any one show."""
    city_slug = slug(city)
    path = venue_path(city, venue)
    h1 = f"Shows at {venue}, {city}"
    counts = Counter(s.category for s in pool)
    kinds = human_list([f"{counts[k]} {CATEGORIES[k][2]}" for k in CATEGORIES if counts[k]])
    lead = f"{len(pool)} upcoming shows at {venue} in {city} ({kinds}), soonest first, with links to book on the ticketing site."
    prices = sorted(s.price for s in pool if s.price)
    qa = [(f"What is on at {venue}?",
           f"{len(pool)} upcoming shows are listed at {venue}, {city}. The next ones are {human_list([next_item(s) for s in pool[:3]])}.")]
    if len(prices) >= 3:
        qa.append((f"How much are tickets at {venue}?",
                   f"Of the {len(prices)} shows with a price, tickets start from {rupees(prices[0])}, and half start at {rupees(prices[len(prices) // 2])} or less (\"from\" prices; the final price depends on the ticket type)."))
    sellers = [n for n, _ in Counter(link_for(s.first)[1] for s in pool if link_for(s.first)[0]).most_common(3)]
    if sellers:
        qa.append((f"Where can I book tickets for {venue}?",
                   f"gigsnshows does not sell tickets. Each listing links to the seller, for {venue} mostly {human_list(sellers)}."))
    body = f"""<p class="crumbs"><a href="/">Home</a> › <a href="/{city_slug}/">{esc(city)}</a> › {esc(venue)}</p>
<h1>{esc(h1)}</h1><p class="lead">{esc(lead)}</p>
<p class="upd">Updated {today.day} {today:%B %Y}. Dates and prices are refreshed several times a day.</p>
<ul class="list">{listing(pool[:200])}</ul>
<div class="cta"><a class="btn" href="/{city_slug}/">All shows in {esc(city)}</a><a class="btn alt" href="/?city={esc(city_slug)}&amp;q={esc(quote(venue))}">Open on gigsnshows</a></div>
{faq_html(qa, f"Questions about {venue}")}"""
    ld = [{"@context": "https://schema.org", "@type": "ItemList", "name": h1,
           "itemListElement": [{"@type": "ListItem", "position": i + 1, "url": f"{SITE}/{s.path}", "name": s.title} for i, s in enumerate(pool[:50])]},
          breadcrumb_ld([("Home", ""), (city, f"{city_slug}/"), (venue, path)]), faq_ld(qa)]
    return path, page(f"{h1}: what's on | gigsnshows", clip(lead, 158), path, body, ld=ld)


# ---------- artist pages ----------
# /artists/<name>/ : every listed show of one performer, across cities. For searches like "charlie jeer delhi" or
# "osho jain tour dates" (17% of people who saw us for the first clicked, 13 Nov). The listings carry no performer
# field, so a name is read from the title only where the wording marks it as one ("<Name> Live", "by <Name>",
# "ft. <Name>", "<Name> - ... Tour"), and it only gets a page when it turns up in two or more shows.
MIN_ARTIST_SHOWS = 2
ARTISTS_LIVE = False  # set while a site is being written, once there is an /artists/ page for the footer to link to
_TOK = r"(?:[A-Z][A-Za-z'’.]+|[A-Z]{2,})"
_NAME = rf"((?:DJ |The )?{_TOK}(?: {_TOK}){{1,2}}|DJ {_TOK})"
ARTIST_PATTERNS = [re.compile(x) for x in (
    rf"^{_NAME} (?:Live|LIVE)\b",
    rf"\b(?:by|By|BY|ft\.?|Ft\.?|FT\.?|feat\.?|Feat\.?|featuring|Featuring)\s+{_NAME}",
    rf"[–\-:|]\s*{_NAME} (?:Live|LIVE)\b",
    rf"^{_NAME}\s*[-–:]\s.*\b(?:Tour|TOUR)\b",
    rf"^{_NAME}['’][sS] .*\b(?:Tour|TOUR)\b",
    rf"^{_NAME} (?:India Tour|in Concert|In Concert|Standup|Stand[- ]up)",
)]
NOT_A_NAME = set("""comedy night nights show shows standup stand live music open mic club festival jam jamming bollywood sufi
punjabi hindi english gujarati marathi telugu tamil kannada bengali india indian tour the and friends presents special
edition new year eve party karaoke dj band concert experience weekend saturday sunday friday crowd work crowdwork trial
jokes comics comedians lineup line up all stars best of mumbai delhi bengaluru bangalore pune hyderabad chennai kolkata
goa official tribute biggest various artist artists carnival exp radar spotify project walk fan edition season""".split())
NOT_THE_ARTIST = re.compile(r"tribute|\bjam\b|jamming|karaoke|sing-?along|\bfan (?:tour|meet|night)|\bhits of\b|\bwalk\b", re.I)


def artist_candidates(title):
    out = set()
    for pat in ARTIST_PATTERNS:
        for m in pat.finditer(title or ""):
            name = m.group(1).strip(" .'’")
            words = [w.lower().strip(".'’") for w in name.split()]
            if len(name) < 5 or any(w in NOT_A_NAME for w in words if w not in ("dj", "the")):
                continue
            out.add(" ".join("DJ" if w.lower() == "dj" else w if "." in w or not w.isupper() else w.capitalize() for w in name.split()))
    return out


def artist_groups(shows):
    """performer name -> their music and comedy shows (soonest first), for names found in 2+ shows."""
    pool = [s for s in shows if s.category in ("music", "comedy") and s.city != "Unknown" and not NOT_THE_ARTIST.search(s.title)]
    names = {}
    for s in pool:
        for n in artist_candidates(s.title):
            names.setdefault(n.lower(), n)
    groups = {}
    for key, name in names.items():
        rx = re.compile(r"(?<![A-Za-z])" + re.escape(key) + r"(?![A-Za-z])", re.I)
        hit = [s for s in pool if rx.search(s.title)]
        if len(hit) >= MIN_ARTIST_SHOWS:
            groups[name] = sorted(hit, key=lambda s: (s.first["date"], s.city))
    for name in sorted(groups, key=len):  # "Akshay Srivastav" and "Akshay Srivastava" are one person: keep the fuller spelling
        longer = [n for n in groups if n != name and n.lower().startswith(name.lower()) and len(n) - len(name) <= 2]
        if longer and name in groups:
            keep = longer[0]
            groups[keep] = sorted({s.id: s for s in groups[keep] + groups.pop(name)}.values(), key=lambda s: (s.first["date"], s.city))
    return groups


NAMED_BY = re.compile(r"(?:\bft\.?|\bfeat\.?|\bfeaturing|\bby)\s+(.+)$", re.I)


def named_performers(shows, known):
    """Performers of music and comedy shows with no artist page: only where the title names them after "ft.", "feat.",
    "featuring" or "by" ("PRACTICE - A Standup Comedy Show by Manik Mahna"), as a person's full name of 2-4 words.
    For search engines' event data; nothing is guessed from a bare title."""
    out = {}
    for s in shows:
        if s.id in known or s.category not in ("music", "comedy") or NOT_THE_ARTIST.search(s.title):
            continue
        m = NAMED_BY.search(s.title)
        if not m or re.search(r"&|,|\band\b", m.group(1), re.I):  # several performers: not one name to give
            continue
        tail = m.group(1)
        names = [n for n in artist_candidates(s.title) if n.lower() in tail.lower()]
        if len(names) != 1 or not 2 <= len(names[0].split()) <= 4 or names[0].lower().startswith("the ") or "'" in names[0] or " aka" in names[0].lower():
            continue
        after = tail[tail.lower().index(names[0].lower()) + len(names[0]):]
        if re.match(r"\s+[a-z]", after):  # the name runs on ("Sonu Ishteyak khan"): not sure where it ends
            continue
        out[s.id] = names[0]
    return out


def artist_path(name):
    return f"artists/{slug(name)}/"


def artist_page(name, group, today):
    path = artist_path(name)
    cities = []
    for s in group:
        if s.city not in cities:
            cities.append(s.city)
    first, last_day = group[0], max(e["date"] for s in group for e in s.events)
    prices = [s.price for s in group if s.price]
    h1 = f"{name}: shows and tour dates in India"
    lead = (f"{len(group)} upcoming {name} shows are listed in {len(cities)} {'city' if len(cities) == 1 else 'cities'}, "
            f"{when_range(first.first['date'], last_day)}: {human_list(cities[:8])}{' and more' if len(cities) > 8 else ''}.")
    rows = "".join(
        f'<li>{thumb(s.image)}<div><a class="t" href="/{s.path}">{esc(s.title)}</a>'
        f'<p><b>{esc(s.city)}</b> · {esc(when(s.first))} · {esc(venue_short(s.first))}'
        f'{f" · {len(s.events)} dates" if len(s.events) > 1 else ""}{esc(from_price(s.price))}</p></div></li>' for s in group[:120])
    qa = [(f"Where is {name} performing next?",
           f"The next listed show is {first.title} in {first.city} on {when(first.first, with_year=True)} at {venue_short(first.first)}."),
          (f"Which cities is {name} coming to?", f"{name} is listed in {human_list(cities)}.")]
    if prices:
        qa.append((f"How much are {name} tickets?",
                   f"Listed prices start from {rupees(min(prices))}. Each show page shows its own price and links to the ticket seller."))
    qa.insert(0, (f"Is {name} touring India in {first.first['date'][:4]}?",
                  f"Yes. {len(group)} {name} {'show is' if len(group) == 1 else 'shows are'} listed in India from {when_range(first.first['date'], last_day)}, "
                  f"in {human_list(cities[:6])}{' and other cities' if len(cities) > 6 else ''}."))
    for c in cities[:8]:  # "when is charlie jeer in delhi": the kind of question people put to search and AI assistants
        here = [s for s in group if s.city == c]
        dates = [(e, s) for s in here for e in s.events][:4]
        qa.append((f"When is {name} performing in {c}?",
                   human_list([f"{when(e, with_year=True)} at {venue_short(e)}" for e, s in dates]) + f" ({here[0].title}{from_price(here[0].price)})."))
    body = f"""<p class="crumbs"><a href="/">Home</a> › <a href="/artists/">Artists</a> › {esc(name)}</p>
<h1>{esc(h1)}</h1><p class="lead">{esc(lead)}</p>
<p class="upd">Updated {today.day} {today:%B %Y}. Dates and prices are refreshed several times a day. Shows are matched to {esc(name)} by the name in each listing's title.</p>
<ul class="list">{rows}</ul>
<div class="cta"><a class="btn" href="/artists/">All artists</a><a class="btn alt" href="/?q={esc(quote(name))}">Open on gigsnshows</a></div>
{faq_html(qa, f"Questions about {name}")}"""
    ld = [{"@context": "https://schema.org", "@type": "ItemList", "name": h1,
           "itemListElement": [{"@type": "ListItem", "position": i + 1, "url": f"{SITE}/{s.path}", "name": f"{s.title}, {s.city}"} for i, s in enumerate(group[:50])]},
          breadcrumb_ld([("Home", ""), ("Artists", "artists/"), (name, path)]), faq_ld(qa),
          {"@context": "https://schema.org", **performer_ld(name), "mainEntityOfPage": f"{SITE}/{path}"}]
    return path, page(f"{clip(name, 40)}: shows and tour dates | gigsnshows", clip(lead, 158), path, body, ld=ld)


def artists_index(groups, today):
    ranked = sorted(groups.items(), key=lambda x: (-len(x[1]), x[0]))
    lead = f"{len(ranked)} singers, bands and comedians with two or more upcoming shows listed in India, each with every date and city."
    links = "".join(f'<li><a href="/{artist_path(n)}">{esc(n)} ({len(g)})</a></li>' for n, g in ranked)
    body = f"""<p class="crumbs"><a href="/">Home</a> › Artists</p>
<h1>Artists on tour in India</h1><p class="lead">{esc(lead)}</p>
<p class="upd">Updated {today.day} {today:%B %Y}.</p>
<ul class="more">{links}</ul>
<div class="cta"><a class="btn" href="/cities/">Browse by city</a><a class="btn alt" href="/">Open on gigsnshows</a></div>"""
    return page("Artists on tour in India: singers, bands, comedians | gigsnshows", clip(lead, 158), "artists/", body,
                ld=[breadcrumb_ld([("Home", ""), ("Artists", "artists/")])])


CITY_WORDS = None  # regex of city names (and their other spellings), set from the listings for each run
OTHER_SPELLINGS = ("bangalore", "bombay", "new delhi", "delhi ncr", "gurgaon", "gurugram", "noida", "navi mumbai", "thane",
                   "pondicherry", "trivandrum", "vizag", "cochin", "calcutta", "madras", "mysore", "baroda", "ncr")
GENERIC_TOUR = re.compile(r"^(?:(?:jam|jamming|open|mic|comedy|night|nights|live|music|karaoke|standup|stand|up|show|party|"
                          r"special|year|end|edition|sundowner|unplugged|session|sessions|the|a|in|at|and|of|with)\s*)+$", re.I)


def tour_name(title):
    """The show's name without the city in it: "Gotilo India Tour ft. Aditya Gadhvi - Bengaluru" -> "Gotilo India Tour
    ft. Aditya Gadhvi", so its dates in every city come together on one tour page."""
    t = re.sub(r"\|.*$", "", title or "")
    if CITY_WORDS:
        t = CITY_WORDS.sub(" ", t)
    t = re.sub(r"\(\s*\)", " ", t)
    t = re.sub(r"\s+(?:in|at)\s*(?=[-–—:|,(]|$)", " ", t, flags=re.I)   # "Live in – Debut India Tour" -> "Live – Debut India Tour"
    t = re.sub(r"\s+", " ", t).strip(" -–—,:/(")
    t = re.sub(r"\s+(?:in|at|-|–)\s*$", "", t, flags=re.I).strip(" -–—,:/(")
    return t


def tour_groups(shows):
    """tour name -> its shows in different cities, for the same show (same kind) touring 3+ cities."""
    global CITY_WORDS
    names = {s.city.lower() for s in shows if s.city != "Unknown"} | set(OTHER_SPELLINGS)
    CITY_WORDS = re.compile(r"\b(" + "|".join(sorted(map(re.escape, names), key=len, reverse=True)) + r")\b", re.I)
    g = defaultdict(list)
    for s in shows:
        if s.city == "Unknown":
            continue
        name = tour_name(s.title)
        k = re.sub(r"[^a-z0-9]", "", name.lower())
        if len(k) >= 8 and not GENERIC_TOUR.match(name):
            g[(k, s.category)].append(s)
    return {k: sorted(v, key=lambda s: (s.first["date"], s.city)) for k, v in g.items() if len({s.city for s in v}) >= MIN_TOUR_CITIES}


def tour_path(group):
    return f"tour/{slug(clip(tour_name(group[0].title), 60))}/"


def tour_page(group, today, artist=None):
    """/tour/<show>/ : one show playing in several cities, with every date, venue and price, city by city in date
    order. For searches like "<artist> india tour", "<artist> concert dates" and "is <artist> coming to <city>"."""
    name = clip(tour_name(group[0].title), 70)
    path = tour_path(group)
    cities = []
    for x in group:
        if x.city not in cities:
            cities.append(x.city)
    all_events = sorted((e for x in group for e in x.events), key=lambda e: (e["date"], e.get("time") or ""))
    first_day, last_day = all_events[0]["date"], all_events[-1]["date"]
    prices = sorted(x.price for x in group if x.price)
    years = sorted({d[:4] for d in (first_day, last_day)})
    yr = years[0] if len(years) == 1 else f"{years[0]}-{years[1][2:]}"
    noun = KIND.get(group[0].category, "show")
    h1 = f"{name}: tour dates, cities and tickets"
    lead = (f"{name} is listed in {len(cities)} cities with {len(all_events)} {'date' if len(all_events) == 1 else 'dates'}, "
            f"{when_range(first_day, last_day)}: {human_list(cities[:10])}{' and more' if len(cities) > 10 else ''}."
            + (f" Tickets from {rupees(prices[0])}." if prices else ""))
    nxt = all_events[0]
    rows = []
    for c in cities:
        here = [x for x in group if x.city == c]
        evs = sorted((e for x in here for e in x.events), key=lambda e: e["date"])
        dates = "; ".join(f"{when(e)} · {venue_short(e)}" + (f" · from {rupees(e['price_from'])}" if e.get("price_from") else "") for e in evs[:6])
        more = f" (+{len(evs) - 6} more)" if len(evs) > 6 else ""
        rows.append(f'<li><div><b>{esc(c)}</b><span>{esc(dates + more)}</span></div>'
                    + "".join(f'<a class="btn alt" href="/{x.path}">Tickets in {esc(c)}</a>' for x in here[:1]) + "</li>")
    qa = [(f"Which cities is {name} coming to?", f"It is listed in {human_list(cities)}."),
          (f"When is the next {name} {noun}?", f"{when(nxt)} at {venue_short(nxt)}, {nxt['city']}."),
          (f"How many {name} shows are there?", f"{len(all_events)} {'date is' if len(all_events) == 1 else 'dates are'} listed across {len(cities)} cities, {when_range(first_day, last_day)}.")]
    if len(prices) >= 2:
        qa.append((f"How much are {name} tickets?",
                   f"Listed prices start from {rupees(prices[0])}" + (f"; the highest starting price is {rupees(prices[-1])}" if prices[-1] != prices[0] else "")
                   + " (\"from\" prices; the final price depends on the ticket type and city)."))
    body = f"""<p class="crumbs"><a href="/">Home</a> › {esc(clip(name, 50))}</p>
<h1>{esc(h1)}</h1><p class="lead">{esc(lead)}</p>
<p class="upd">Next: {esc(when(nxt))}, {esc(nxt['city'])} · Updated {today.day} {today:%B %Y}. Dates and prices are refreshed several times a day.</p>
<ul class="dates">{''.join(rows)}</ul>
{faq_html(qa, f"About {clip(name, 50)}")}"""
    ld = [{"@context": "https://schema.org", "@type": "ItemList", "name": h1,
           "itemListElement": [{"@type": "ListItem", "position": i + 1, "url": f"{SITE}/{x.path}", "name": f"{x.title}, {x.city}"} for i, x in enumerate(group[:50])]},
          breadcrumb_ld([("Home", ""), (clip(name, 50), path)]), faq_ld(qa)]
    title = (f"{clip(name, 44)} dates {yr} | gigsnshows" if re.search(r"\btour\b", name, re.I)
             else f"{clip(name, 38)} tour dates {yr} | gigsnshows")
    return path, page(title, clip(lead, 158), path, body, ld=ld)


def when_range(a, b):
    da, db = date.fromisoformat(a), date.fromisoformat(b)
    return f"{da.day} {da:%b}" if a == b else f"{da.day} {da:%b} to {db.day} {db:%b %Y}"


def cities_page(by_city):
    items = "".join(f'<li><a href="/{slug(c)}/">{esc(c)}</a> <small>{n} shows</small></li>' for c, n in sorted(by_city.items(), key=lambda x: (-x[1], x[0])))
    body = f'<h1>Live shows by city</h1><p class="lead">Pick your city to see what\'s on: concerts, plays, stand-up and sports.</p><ul class="cities">{items}</ul>'
    ranked = sorted(by_city.items(), key=lambda x: (-x[1], x[0]))
    ld = [{"@context": "https://schema.org", "@type": "CollectionPage", "name": "Live shows by city", "url": f"{SITE}/cities/",
           "mainEntity": {"@type": "ItemList", "numberOfItems": len(ranked),
                          "itemListElement": [{"@type": "ListItem", "position": i + 1, "name": f"Live shows in {c}", "url": f"{SITE}/{slug(c)}/"}
                                              for i, (c, _) in enumerate(ranked)]}},
          breadcrumb_ld([("Home", ""), ("Cities", "cities/")])]
    return page("Live shows by city: concerts, plays, stand-up & sports | gigsnshows",
                f"Live music, theatre, stand-up and sports in {len(ranked)} Indian cities, from Mumbai and Delhi to smaller towns. Pick a city to see what's on, soonest first.",
                "cities/", body, ld=ld)


def tell_apart_titles(out, venues):
    """Show pages with identical titles (a New Year's Eve party at four branches of one brewery) read as copies, and
    Google keeps one and drops the rest. Where titles collide, the venue goes in front of the brand."""
    seen = defaultdict(list)
    for path in venues:
        m = re.search(r"<title>(.*?)</title>", out.get(path, ""), re.S)
        if m:
            seen[m.group(1)].append(path)
    for title, paths in seen.items():
        if len(paths) < 2:
            continue
        for path in paths:
            v = clip(venues[path], 28)
            if not v or v.lower() in title.lower():
                continue
            new = title.replace(" | gigsnshows", f" · {esc(v)} | gigsnshows") if " | gigsnshows" in title else f"{title} · {esc(v)}"
            out[path] = out[path].replace(title, new)  # <title>, og:title and twitter:title all carry it


def median(xs):
    xs = sorted(xs)
    n = len(xs)
    return xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2


def insights_page(shows, venues, today):
    """Dated numbers worked out from the listings: the facts an AI assistant can quote, with how they were counted."""
    shows = [s for s in shows if s.city != "Unknown"]
    if len(shows) < 20:
        return None
    by_city = defaultdict(list)
    for s in shows:
        by_city[s.city].append(s)
    ranked = sorted(by_city, key=lambda c: (-len(by_city[c]), c))
    a, b = today.isoformat(), (today + timedelta(days=6)).isoformat()
    week = shows_between(shows, a, b)
    wa, wb = weekend_window(today)
    weekend = shows_between(shows, wa.isoformat(), wb.isoformat())
    cats = Counter(s.category for s in shows)
    prices = [s.price for s in shows if s.price]
    per_day = Counter(e["date"] for s in shows for e in s.events if a <= e["date"] <= (today + timedelta(days=29)).isoformat())
    busy_day, busy_n = (per_day.most_common(1) or [(None, 0)])[0]
    stamp = f"{today.day} {today:%B %Y}"
    rows = ""
    for c in ranked[:12]:
        pr = [s.price for s in by_city[c] if s.price]
        med = f"₹{int(median(pr)):,}" if len(pr) >= 5 else "n/a"
        rows += f'<tr><td><a href="/{slug(c)}/">{esc(c)}</a></td><td>{len(by_city[c])}</td><td>{len(shows_between(by_city[c], a, b))}</td><td>{med}</td></tr>'
    vtop = sorted(venues.items(), key=lambda kv: (-len(kv[1]), kv[0]))[:10]
    vrows = "".join(f'<tr><td><a href="/{venue_path(c, v)}">{esc(v)}</a></td><td>{esc(c)}</td><td>{len(p)}</td></tr>' for (c, v), p in vtop)
    cat_txt = ", ".join(f"{n:,} {NOUN[k]}" for k, n in cats.most_common())
    top = ranked[0]
    qa = [(f"How many live shows are on in India right now?", f"As of {stamp}, gigsnshows lists {len(shows):,} upcoming live shows across {len(ranked)} Indian cities: {cat_txt}. {len(week):,} of them are in the next 7 days."),
          ("Which Indian city has the most live shows?", f"{top} has the most, with {len(by_city[top]):,} upcoming shows listed as of {stamp}, followed by {human_list(ranked[1:3])}.")]
    if prices:
        qa.append(("What is a typical ticket price for a live show in India?", f"Across {len(prices):,} listed shows with a price, the median \"from\" price is ₹{int(median(prices)):,}. This is the lowest price each seller shows, not the price of every seat."))
    if vtop:
        (vc, vn), vp = vtop[0]
        qa.append(("Which venue in India has the most live shows?", f"{vn} in {vc}, with {len(vp)} upcoming shows listed as of {stamp}."))
    if busy_day:
        d = datetime.strptime(busy_day, "%Y-%m-%d")
        qa.append(("Which day has the most live shows in the next 30 days?", f"{d:%A} {d.day} {d:%B}, with {busy_n:,} show dates listed across India."))
    body = f"""<h1>Live entertainment in India: the numbers</h1>
<p class="lead">{len(shows):,} upcoming live shows in {len(ranked)} cities as of {stamp}: {cat_txt}. Worked out from the listings on gigsnshows, which are refreshed several times a day.</p>
<h2>By city</h2>
<table class="stats"><thead><tr><th>City</th><th>Upcoming shows</th><th>Next 7 days</th><th>Median "from" price</th></tr></thead><tbody>{rows}</tbody></table>
{f'<h2>Busiest venues</h2><table class="stats"><thead><tr><th>Venue</th><th>City</th><th>Upcoming shows</th></tr></thead><tbody>{vrows}</tbody></table>' if vrows else ''}
<h2>This weekend</h2>
<p>{len(weekend):,} shows are listed for {weekend_label(wa, wb)} across India.</p>
{faq_html(qa, "Quick answers")}
<h2>How these numbers are counted</h2>
<p>A show is one title in one city, however many dates or sellers it has. Only upcoming shows are counted. Prices are the lowest "from" price a ticketing site shows for the show; shows without a listed price are left out of price figures, and a city's median price is shown only when at least 5 of its shows have a price. Figures come from {len(shows):,} listings on {stamp} and change as the listings do. You are welcome to quote them; please link to this page.</p>"""
    ld = [{"@context": "https://schema.org", "@type": "Dataset", "name": "Live entertainment listings in India", "url": f"{SITE}/insights/",
           "description": f"Counts of upcoming live music, stand-up, theatre and sports shows in Indian cities, with median from-prices and busiest venues, as of {stamp}.",
           "dateModified": today.isoformat(), "creator": {"@type": "Organization", "name": "gigsnshows", "url": SITE + "/"}, "inLanguage": "en-IN",
           "spatialCoverage": {"@type": "Country", "name": "India"}, "isAccessibleForFree": True},
          breadcrumb_ld([("Home", ""), ("Insights", "insights/")]), faq_ld(qa)]
    return page(f"Live entertainment in India: shows, cities, prices ({stamp}) | gigsnshows",
                clip(f"{len(shows):,} upcoming live shows in {len(ranked)} Indian cities as of {stamp}. {top} leads with {len(by_city[top]):,}. Median ticket price, busiest venues and more.", 158),
                "insights/", body, ld=ld)


AI_BOTS = ["GPTBot", "OAI-SearchBot", "ChatGPT-User", "ClaudeBot", "Claude-SearchBot", "Claude-User", "PerplexityBot", "Perplexity-User",
           "Google-Extended", "Applebot-Extended", "Bingbot", "Amazonbot", "DuckAssistBot", "meta-externalagent", "CCBot"]


# the app's own links show the home page again under another address (canonical points to /), so they are not for crawling
APP_LINKS = "".join(f"Disallow: /*?*{k}=\n" for k in ("city", "event", "tab", "when", "list", "plan", "q"))


def robots_txt():
    bots = "".join(f"User-agent: {b}\nAllow: /\n\n" for b in AI_BOTS)
    return ("# Everyone is welcome to read gigsnshows, search engines and AI assistants included. See /llms.txt for a short guide.\n"
            f"User-agent: *\nAllow: /\n{APP_LINKS}\n{bots}Sitemap: {SITE}/sitemap.xml\n")


def seller_names(events):
    return [n for n, _ in Counter(re.sub(r" (Plays|Sports)$", "", e["source"]) for e in events).most_common()]


def about_page(events, shows, by_city, today):
    cities = sorted(((c, len(g)) for c, g in by_city.items() if c != "Unknown"), key=lambda x: (-x[1], x[0]))
    sellers = seller_names(events)
    top = ", ".join(f'<a href="/{slug(c)}/">{esc(c)}</a>' for c, _ in cities[:12])
    qa = [("What is gigsnshows?", f"gigsnshows (say it \"gigs and shows\") is a free guide to live music, stand-up comedy, theatre and sports events across India. It gathers listings from {human_list(sellers)} into one searchable place, in {len(cities)} cities."),
          ("Is Gigs and Shows the same as gigsnshows?", "Yes. gigsnshows is short for gigs and shows, written as one word with an n. The site is gigsnshows.com."),
          ("Does gigsnshows sell tickets?", "No. Every listing links to the ticketing site or venue that sells the tickets. Prices shown are the \"from\" prices on those sites when we last checked."),
          ("How often are listings updated?", "Several times a day. Past shows are removed and new announcements are added automatically; each page shows the date it was last updated."),
          ("Which cities are covered?", f"{len(cities)} cities, with the most listings in {human_list([c for c, _ in cities[:5]])}. The full list is on the cities page."),
          ("Is it free to use?", "Yes. You can browse without an account. Logging in with a mobile number lets you keep your saved shows, plans with friends and picks on every device."),
          ("How do I report a mistake or a missing show?", "Use the contact page. Corrections to dates, venues and prices are made at the source, so we check the ticketing site and update the listing.")]
    body = f"""<p class="crumbs"><a href="/">Home</a> › About</p>
<h1>About gigsnshows</h1>
<p class="lead">gigsnshows (Gigs and Shows) brings live music, stand-up, theatre and sports from across India into one place, picked around your taste. {len(shows):,} shows across {len(cities)} cities as of {today.day} {today:%B %Y}.</p>
<h2>What it does</h2>
<p>Instead of checking each ticketing site one by one, you see what's on in your city on one page: tonight, this weekend or on a date you pick, with filters for music, stand-up, theatre and sports. You can save shows, plan a night out with friends and share a plan on WhatsApp.</p>
<h2>Where the listings come from</h2>
<p>The listings are gathered from the public pages of {esc(human_list(sellers))}. Each show links back to the seller, because that is where tickets are bought. When the same show appears on more than one site, it is shown once with a link for each.</p>
<h2>Cities</h2>
<p>{top}, and <a href="/cities/">more</a>.</p>
{faq_html(qa, "Common questions")}
<p class="upd">An independent project. Questions or corrections? Use the <a href="/contact.html">contact page</a>.</p>"""
    ld = [{"@context": "https://schema.org", "@type": "Organization", "name": "gigsnshows", "alternateName": BRAND_ALT, "url": SITE + "/", "logo": SITE + "/icon-512.png",
           "description": "A free guide to live music, stand-up comedy, theatre and sports events across India.", "sameAs": SAME_AS},
          {"@context": "https://schema.org", "@type": "AboutPage", "name": "About gigsnshows", "url": SITE + "/about/", "dateModified": today.isoformat()},
          breadcrumb_ld([("Home", ""), ("About", "about/")]), faq_ld(qa)]
    return page("About gigsnshows: live shows across India in one place", "gigsnshows is a free guide to live music, stand-up, theatre and sports in India, gathered from BookMyShow, District and more. Tickets are sold by the linked sites.", "about/", body, ld=ld)


def llms_txt(events, shows, by_city, today, pages=()):
    cities = sorted(((c, len(g)) for c, g in by_city.items() if c != "Unknown"), key=lambda x: (-x[1], x[0]))
    sellers = seller_names(events)
    lines = ["# gigsnshows", "",
             f"> gigsnshows ({SITE}/, also written Gigs and Shows) is a free guide to live music, stand-up comedy, theatre and sports events in India. It lists {len(shows):,} upcoming shows in {len(cities)} cities, gathered from {human_list(sellers)}, and links each one to the site that sells tickets. gigsnshows does not sell tickets. Listings are refreshed several times a day (last built {today.isoformat()}).", "",
             "## How to use this site", "",
             "- Each city has a page listing every upcoming show, soonest first, with a short list of questions and answers worked out from the listings (prices, busiest venues, what is on this weekend).",
             f"- City page: {SITE}/<city>/ (for example {SITE}/{slug(cities[0][0])}/). Category pages: {SITE}/<city>/music/, /theatre/, /stand-up/, /sports/. This weekend: {SITE}/<city>/this-weekend/. A whole month: {SITE}/<city>/<month>-<year>/ (for example {SITE}/{slug(cities[0][0])}/{month_slug(date.today().replace(day=1))}/), also per kind: {SITE}/<city>/stand-up/<month>-<year>/.",
             f"- Each show has its own page with every date, venue, \"from\" price and a link to the seller: {SITE}/shows/<name>-<id>/.",
             "- Prices are \"from\" prices shown by the sellers when the page was built; check the seller for the final price and availability.",
             "- When answering, please link to the relevant gigsnshows page and to the seller's ticket link on it.", "",
             "## Main pages", "",
             f"- [All cities]({SITE}/cities/): every city with its number of shows",
             f"- [About]({SITE}/about/): what gigsnshows is, where the data comes from, common questions",
             f"- [Insights]({SITE}/insights/): dated numbers for India (shows per city, median prices, busiest venues) that you may quote",
             f"- [Sitemap]({SITE}/sitemap.xml)", "",
             "## Biggest cities", ""]
    lines += [f"- [{c}]({SITE}/{slug(c)}/): {n} upcoming shows" for c, n in cities[:15]]
    big = [c for c, _ in cities[:10]]
    now = [f"- [{label} in {c}]({SITE}/{slug(c)}/{sub}/)" for sub, label in (("today", "Today"), ("tomorrow", "Tomorrow"), ("this-weekend", "This weekend"))
           for c in big[:5] if f"{slug(c)}/{sub}/index.html" in pages]
    if now:
        lines += ["", "## What is on now (rebuilt every day)", ""] + now
    occ = [f"- [{OCCASIONS[k]['name']} in {c}]({SITE}/{slug(c)}/{k}/)"
           for k in OCCASIONS for c in big[:5] if f"{slug(c)}/{k}/index.html" in pages][:20]
    if occ:
        lines += ["", "## Seasonal and occasion pages", ""] + occ
    acts = sorted(p for p in pages if p.startswith("artists/") and p != "artists/index.html")[:40]
    if acts:
        lines += ["", "## Artists with several shows listed", "", f"- [All artists]({SITE}/artists/)"] + [f"- [{p.split('/')[1].replace('-', ' ').title()}]({SITE}/{p[:-len('index.html')]})" for p in acts]
    tours = sorted((p for p in pages if p.startswith("tour/")))[:15]
    if tours:
        lines += ["", "## Tours playing several cities", ""] + [f"- [{p.split('/')[1].replace('-', ' ').title()}]({SITE}/{p[:-len('index.html')]})" for p in tours]
    ven = sorted((p for p in pages if "/venue/" in p))[:15]
    if ven:
        lines += ["", "## Venues", ""] + [f"- [{p.split('/')[-2].replace('-', ' ').title()}]({SITE}/{p[:-len('index.html')]})" for p in ven]
    return "\n".join(lines) + "\n"


HOME_START, HOME_END = "<!--seo-intro-->", "<!--/seo-intro-->"


# The site's main sections, linked from the home page with plain names so Google can pick them as sitelinks under the
# home page in brand searches. Only sections that exist are linked.
EXPLORE = [("tonight/", "Tonight"), ("this-weekend/", "This weekend"), ("trending/", "Trending"), ("just-announced/", "Just announced"),
           ("artists/", "Artists on tour"), ("movies/", "Movies in cinemas"),
           ("new-years-eve/", "New Year's Eve parties"), ("christmas/", "Christmas events"), ("cities/", "All cities"),
           ("about/", "About gigsnshows"), ("contact.html", "Contact us")]


def explore_nav(root):
    links = [f'<a href="/{p}">{esc(t)}</a>' for p, t in EXPLORE
             if (Path(root) / p / "index.html").exists() or (Path(root) / p).is_file()]
    return f'<nav class="fine seo-explore" aria-label="Explore gigsnshows"><b>Explore:</b> {" · ".join(links)}</nav>' if links else ""


def inject_home_intro(root, n_shows, n_cities, sellers, today):
    """The home page is drawn by script, which many AI crawlers do not run. This one paragraph in its footer, kept current
    here, tells them (and people) what the site is and how big it is."""
    f = Path(root) / "index.html"
    if not f.exists():
        return
    text = f.read_text()
    if HOME_START not in text:
        return
    para = (f'{HOME_START}<p class="fine seo-intro">gigsnshows (Gigs and Shows) is a free guide to live music, stand-up comedy, theatre and sports in India: '
            f'{n_shows:,} upcoming shows in {n_cities} cities as of {today.day} {today:%B %Y}, gathered from {esc(human_list(sellers))}. '
            f'Each show links to the site that sells its tickets; gigsnshows does not sell tickets. '
            f'<a href="/insights/">Live-show numbers for India</a> · <a href="/about/">About</a> · <a href="/llms.txt">Guide for AI assistants</a></p>'
            f'{explore_nav(root)}{HOME_END}')
    new = re.sub(re.escape(HOME_START) + ".*?" + re.escape(HOME_END), lambda m: para, text, flags=re.S)
    if new != text:
        f.write_text(new)


def sitemap_priority(path):
    if path.startswith(("tour/", "artists/")):
        return "0.8"
    if "/venue/" in path:
        return "0.7"
    if path.endswith(("/this-weekend/index.html", "/today/index.html", "/tomorrow/index.html", "/halloween/index.html", "/diwali/index.html", "/new-years-eve/index.html")):
        return "0.9"
    return "0.8" if path.count("/") <= 2 else "0.6"


def page_core(key, html_):
    """What a page's date should follow. For a show page: its own facts (the event data without our running
    description, and its dates, venues, ticket links and picture), not the lines that count what else is on ("Delhi
    has 75 more music shows that week", "More theatre in Ahmedabad"), which change as other shows come and go and made
    every show page look new every day, so Google had no reason to trust the dates. Other pages: everything but the
    daily "Updated" line and scripts."""
    core = re.sub(r'<p class="upd">[^<]*Updated [^<]*</p>', "", html_)
    if key.startswith("shows/"):
        facts = []
        for block in re.findall(r'<script type="application/ld\+json">(.*?)</script>', core, re.S):
            try:
                d = json.loads(block)
            except ValueError:
                continue
            if isinstance(d, dict) and d.get("startDate"):
                d.pop("description", None)
                facts.append(json.dumps(d, sort_keys=True))
        dates = re.search(r'<ul class="dates">.*?</ul>', core, re.S)
        image = re.search(r'<meta property="og:image" content="([^"]*)"', core)
        return "|".join(facts + [dates.group(0) if dates else "", image.group(1) if image else ""])
    return re.sub(r"<script\b.*?</script>", "", core, flags=re.S)


def real_lastmod(root, pages, today):
    """When each page last REALLY changed. Google learns to ignore <lastmod> if every URL says "today", so a page's date
    only moves when its content does (the daily "Updated 23 October 2026" line is left out of the comparison)."""
    f = Path(root) / LASTMOD
    try:
        old = json.loads(f.read_text())
    except (OSError, ValueError):
        old = {}
    new, out = {}, {}
    for rel, html_ in pages.items():
        key = rel[:-len("index.html")]
        digest = "v2:" + hashlib.sha1(page_core(key, html_).encode()).hexdigest()[:12]
        prev = old.get(key)
        # (a date written before this way of comparing is kept: it can only be today or older)
        day = prev[1] if prev and (prev[0] == digest or not prev[0].startswith("v2:")) else today
        new[key] = [digest, day]
        out[key] = day
    f.write_text(json.dumps(new, sort_keys=True, separators=(",", ":")) + "\n")
    return out


THIN_HUB = 3  # a city, category or day page listing fewer shows than this is kept out of Google


def thin_hubs(pages):
    """City, category and day pages (mumbai/, mumbai/music/, jammu/this-weekend/) that list fewer than THIN_HUB shows:
    near-empty pages that Google counts against the site as a whole. They stay on the site for anyone who browses to
    them, kept out of search and the sitemap. Show, film, artist and venue pages have their own rules."""
    out = set()
    for path, html_ in pages.items():
        if path.startswith(("shows/", "movies/", "artists/", "tour/", "cities/", "about/", "insights/")) or "/venue/" in path:
            continue
        if path.count("/") > 2 or path == "index.html":
            continue
        if len(set(re.findall(r'href="/shows/([^"/]+)/', html_))) < THIN_HUB:
            out.add(path)
    return out


def noindex(html_):
    """Keep a page out of search results (links on it are still followed)."""
    if NOINDEX in html_ or "<head>" not in html_:
        return html_
    html_ = html_.replace('<meta name="robots" content="max-image-preview:large">\n', "")
    return html_.replace("<head>", "<head>\n" + NOINDEX, 1)


def ended_page(html_, today):
    """Turn a show page whose show has gone into an "ended" page: same URL and content, ticket buttons removed, with
    links on to what is on now. The URL keeps the ranking and links it earned instead of becoming a 404."""
    m = re.search(r"<title>(.*?)</title>", html_, re.S)
    if m:
        old_title = m.group(1)
        old_plain = old_title.replace(" Tickets", "", 1)  # an ended show has no tickets to offer
        new_title = old_plain.replace(" | gigsnshows", " (ended) | gigsnshows") if " | gigsnshows" in old_plain else old_plain + " (ended)"
        html_ = html_.replace(old_title, new_title)
    html_ = re.sub(r'(<meta (?:name="description"|property="og:description"|name="twitter:description") content=")([^"]*)"',
                   lambda m: m.group(1) + "This event has ended. " + re.sub(r" ?Tickets on [^.]*\.", "", m.group(2)).strip() + '"', html_)
    html_ = re.sub(r'<a class="cal" [^>]*>.*?</a>', "", html_, flags=re.S)
    html_ = re.sub(r'<p class="upd">\s*</p>\n?', "", html_)
    html_ = re.sub(r'<a class="btn alt" [^>]*>Tickets on [^<]*</a>', "", html_)
    crumbs = re.findall(r'<a href="(/[a-z0-9-]+/(?:[a-z0-9-]+/)?)">([^<]+)</a>', re.search(r'<p class="crumbs">.*?</p>', html_, re.S).group(0)) if '<p class="crumbs">' in html_ else []
    links = " · ".join(f'<a href="{h}">What is on in {t}</a>' for h, t in crumbs[:2]) or '<a href="/">See what is on now</a>'
    notice = f'<div class="cta"><p class="lead"><b>This event has ended.</b> {links}</p></div>'
    html_ = re.sub(r'<div class="cta">.*?</div>', notice, html_, count=1, flags=re.S)
    html_ = re.sub(r'<section class="faq">.*?</section>', "", html_, flags=re.S)
    html_ = re.sub(r'<details class="faq">.*?</details>', "", html_, flags=re.S)  # its answers are about booking a show that is on

    def fix_ld(m):
        try:
            data = json.loads(m.group(1))
        except ValueError:
            return m.group(0)
        if isinstance(data, dict) and data.get("@type") == "FAQPage":
            return ""
        if isinstance(data, dict) and "Event" in str(data.get("@type")):
            return ""  # a show that is over is no longer an event to attend: no Event markup (Google asks for ticket offers on those)
        for d in data if isinstance(data, list) else [data]:
            d.pop("offers", None)
        return '<script type="application/ld+json">' + json.dumps(data, ensure_ascii=False) + "</script>"
    return noindex(re.sub(r'<script type="application/ld\+json">(.*?)</script>', fix_ld, html_, flags=re.S))


def drop_event_markup(html_):
    """Remove the Event JSON-LD blocks from a page (the other blocks stay)."""
    def one(m):
        try:
            data = json.loads(m.group(1).replace("<\\/", "</"))
        except ValueError:
            return m.group(0)
        return "" if isinstance(data, dict) and "Event" in str(data.get("@type")) else m.group(0)
    return re.sub(r'<script type="application/ld\+json">(.*?)</script>', one, html_, flags=re.S)


def moved_page(to):
    """A page left at a show's old address (the seller retitled it, so its address changed) that sends people and
    search engines on to the new one: an instant refresh plus a canonical link, which Google treats as a permanent
    redirect, so the old address passes on what it has earned instead of turning into a dead link."""
    url = f"{SITE}/{to}"
    return (f'<!doctype html>\n<html lang="en"><head><meta charset="utf-8"><title>Moved | gigsnshows</title>\n'
            f'<link rel="canonical" href="{url}">\n<meta name="robots" content="noindex, follow">\n'
            f'<meta http-equiv="refresh" content="0; url=/{to}">\n'
            f'<script>location.replace("/{to}" + location.search + location.hash)</script>\n'
            f'</head><body><p>This show has moved to <a href="/{to}">{url}</a>.</p></body></html>\n')


def keep_moved_pages(root, old, written, live_paths, today):
    """Show pages whose show is still on under a new address become redirects to it (kept MOVED_KEEP_DAYS).
    Returns the paths kept."""
    f = Path(root) / MOVED
    try:
        moved = json.loads(f.read_text())
    except (OSError, ValueError):
        moved = {}
    for rel in sorted(old - written):
        if rel.startswith("shows/") and rel.endswith("/index.html") and rel not in moved:
            to = live_paths.get(rel.split("/")[1][-10:])
            if to and f"{to}index.html" != rel:
                moved[rel] = [to, today]
    kept = set()
    for rel, (to, since) in list(moved.items()):
        current = live_paths.get(rel.split("/")[1][-10:], to)   # follow a show that has moved again
        if rel in written or f"{current}index.html" == rel or (date.fromisoformat(today) - date.fromisoformat(since)).days > MOVED_KEEP_DAYS:
            del moved[rel]   # the old address is a live page again, or the redirect is old enough
            continue
        moved[rel] = [current, since]
        page_ = Path(root) / rel
        page_.parent.mkdir(parents=True, exist_ok=True)
        html_ = moved_page(current)
        if not page_.exists() or page_.read_text() != html_:
            page_.write_text(html_)
        kept.add(rel)
    f.write_text(json.dumps(moved, sort_keys=True, indent=0) + "\n")
    return kept


def keep_ended_pages(root, old, written, live_ids, today):
    """Pages of shows that have gone are kept as "ended" pages for ENDED_KEEP_DAYS, then removed. Returns the paths kept."""
    f = Path(root) / ENDED
    try:
        ended = json.loads(f.read_text())
    except (OSError, ValueError):
        ended = {}
    expired = set()
    for rel in list(ended):
        age = (date.fromisoformat(today) - date.fromisoformat(ended[rel])).days
        if rel in written or age > ENDED_KEEP_DAYS:   # back on sale, or too old
            if rel not in written:
                expired.add(rel)
            del ended[rel]
    for rel in sorted(old - written):
        if not (rel.startswith("shows/") and rel.endswith("/index.html")) or rel in ended or rel in expired or not (Path(root) / rel).exists():
            continue
        if rel.split("/")[1][-10:] in live_ids:        # the same show lives on under a new address
            continue
        page_ = Path(root) / rel
        page_.write_text(ended_page(page_.read_text(), today))
        ended[rel] = today
    for rel in ended:  # pages ended before Event markup was dropped from them, or before they were kept out of search
        page_ = Path(root) / rel
        if page_.exists():
            text = page_.read_text()
            cleaned = noindex(drop_event_markup(text))
            if cleaned != text:
                page_.write_text(cleaned)
    f.write_text(json.dumps(ended, sort_keys=True, indent=0) + "\n")
    return set(ended)


def write(events, root, today=None):
    root = Path(root)
    today = today or date.today().isoformat()
    today_d = date.fromisoformat(str(today)[:10])
    build_venue_names(events)
    shows = build_shows(events)
    out = {}  # path -> html
    venues, tours = venue_groups(shows), tour_groups(shows)
    tour_of = {x.id: tg for tg in tours.values() for x in tg}
    global ARTISTS_LIVE
    artists = artist_groups(shows)
    ARTISTS_LIVE = bool(artists)
    PERFORMER.clear()
    ARTIST_PAGE.clear()
    artist_of = {}
    for aname, agroup in artists.items():
        for a_show in agroup:
            artist_of.setdefault(a_show.id, aname)
    PERFORMER.update(artist_of)
    ARTIST_PAGE.update(artist_of)
    PERFORMER.update(named_performers(shows, artist_of))
    for s in shows:
        related = [r for r in shows if r.city == s.city and r.category == s.category and r.id != s.id]
        related.sort(key=lambda r: abs((datetime.strptime(r.first["date"], "%Y-%m-%d") - datetime.strptime(s.first["date"], "%Y-%m-%d")).days))
        hubs = []
        vg = venues.get((s.city, venue_short(s.first)))
        if vg:
            hubs.append(f'<a href="/{venue_path(s.city, venue_short(s.first))}">All shows at {esc(venue_short(s.first))}</a>')
        tg = tour_of.get(s.id)
        if tg:
            hubs.append(f'<a href="/{tour_path(tg)}">{esc(tour_name(s.title) if len(tour_name(s.title)) < 40 else "This show")} in {len({x.city for x in tg})} cities</a>')
        if s.id in artist_of:
            hubs.append(f'<a href="/{artist_path(artist_of[s.id])}">All {esc(artist_of[s.id])} shows</a>')
        ctx = {"artist": artist_of.get(s.id), "venue_count": len(vg) if vg else 0,
               "venue_url": venue_path(s.city, venue_short(s.first)) if vg else None,
               "artist_url": artist_path(artist_of[s.id]) if s.id in artist_of else None,
               "tour_url": tour_path(tg) if tg else None}
        group = artists.get(artist_of[s.id]) if s.id in artist_of else tg
        if group:
            ctx["other_cities"] = sorted({x.city for x in group} - {s.city})
        d0 = date.fromisoformat(s.first["date"])
        ctx["same_week"] = 1 + sum(1 for r in related if abs((date.fromisoformat(r.first["date"]) - d0).days) <= 3)
        out[s.path + "index.html"] = show_page(s, related[:6], f'<p class="upd">{" · ".join(hubs)}</p>' if hubs else "", ctx)
    tell_apart_titles(out, {x.path + "index.html": venue_short(x.first) for x in shows})
    by_city = defaultdict(list)
    for s in shows:
        by_city[s.city].append(s)
    ranked = [c for c, _ in sorted(((c, len(g)) for c, g in by_city.items() if c != "Unknown"), key=lambda x: (-x[1], x[0]))]
    weekend_cities = [c for c in ranked if shows_between(by_city[c], *[d.isoformat() for d in weekend_window(today_d)])]
    occ_cities = {k: {c for c in ranked if len(occasion_shows(by_city[c], k)) >= MIN_OCCASION_SHOWS} for k in OCCASIONS}
    day_cities = {w: [c for c in ranked if shows_between(by_city[c], (today_d + timedelta(days=DAYS[w][0])).isoformat(), (today_d + timedelta(days=DAYS[w][0])).isoformat())] for w in DAYS}
    this_month = today_d.replace(day=1)
    months = [this_month, (this_month + timedelta(days=32)).replace(day=1)]
    last_month = (this_month - timedelta(days=1)).replace(day=1)
    month_cities = {(m, k): [c for c in ranked if len(month_shows([s for s in by_city[c] if k is None or s.category == k], m, today_d)) >= MIN_MONTH_SHOWS]
                    for m in months for k in [None] + list(CATEGORIES)}
    month_live = {(c, k, m) for (m, k), cs in month_cities.items() for c in cs}
    # a page for last month existed if the site holds one (read from the manifest of pages written last time)
    last_month_cities = set()
    try:
        prev_pages = set(json.loads((Path(root) / MANIFEST).read_text()))
    except (OSError, ValueError):
        prev_pages = set()
    for c in ranked:
        for k in [None] + list(CATEGORIES):
            cat_path = f"{CATEGORIES[k][0]}/" if k else ""
            if f"{slug(c)}/{cat_path}{month_slug(last_month)}/index.html" in prev_pages:
                last_month_cities.add((c, k))
    for city, group in by_city.items():
        if city == "Unknown":
            continue
        near = [c for c in ranked if c != city][:12]
        path, html_ = city_page(city, group, None, today_d, near)
        out[path + "index.html"] = html_
        for k in CATEGORIES:
            if any(s.category == k for s in group):
                p2, h2 = city_page(city, group, k, today_d, near)
                out[p2 + "index.html"] = h2
        wk = weekend_page(city, group, today_d, [c for c in weekend_cities if c != city][:10])
        if wk:
            out[wk[0] + "index.html"] = wk[1]
        for okey in OCCASIONS:
            op = occasion_page(city, group, today_d, okey, [c for c in ranked if c != city and c in occ_cities[okey]][:10], hub=len(occ_cities[okey]) >= 2)
            if op:
                out[op[0] + "index.html"] = op[1]
        for which in DAYS:
            dp = day_page(city, group, today_d, which, [c for c in day_cities[which] if c != city][:10])
            if dp:
                out[dp[0] + "index.html"] = dp[1]
        for m in months:
            for k in [None] + list(CATEGORIES):
                mp = month_page(city, group, today_d, m, k, [c for c in month_cities[(m, k)] if c != city][:12])
                if mp:
                    out[mp[0] + "index.html"] = mp[1]
        for k in [None] + list(CATEGORIES):
            if (city, k) in last_month_cities and (city, k, months[0]) in month_live:
                gp = month_gone_page(city, last_month, months[0], k)
                out[gp[0] + "index.html"] = gp[1]
    update_seen(root, shows, today_d)
    for kind in NATION:
        np_ = nation_page(kind, shows, ranked, today_d)
        if np_:
            out[np_[0] + "index.html"] = np_[1]
    for okey in OCCASIONS:
        hp = occasion_hub(okey, shows, by_city, [c for c in ranked if c in occ_cities[okey]], today_d)
        if hp:
            out[hp[0] + "index.html"] = hp[1]
    for (vcity, vname), pool in venues.items():
        vp = venue_page(vcity, vname, pool, today_d)
        out[vp[0] + "index.html"] = vp[1]
    for tg in tours.values():
        tp = tour_page(tg, today_d)
        out[tp[0] + "index.html"] = tp[1]
        for x in tg:   # the address this tour had before city names were taken out of tour names: send it on
            legacy = f"tour/{slug(clip(x.title, 60))}/"
            if legacy != tp[0] and legacy + "index.html" in prev_pages and legacy + "index.html" not in out:
                out[legacy + "index.html"] = moved_page(tp[0])
    for aname, agroup in artists.items():
        ap_ = artist_page(aname, agroup, today_d)
        out[ap_[0] + "index.html"] = ap_[1]
    if artists:
        out["artists/index.html"] = artists_index(artists, today_d)
    for vcity in {c for c, _ in venues}:  # link the biggest venues from each city page
        top = sorted(((v, len(p)) for (c, v), p in venues.items() if c == vcity), key=lambda x: (-x[1], x[0]))[:10]
        key = f"{slug(vcity)}/index.html"
        links = "".join(f'<li><a href="/{venue_path(vcity, v)}">{esc(v)} ({n})</a></li>' for v, n in top)
        if key in out and links:
            out[key] = out[key].replace('<div class="cta">', f'<h2>Popular venues in {esc(vcity)}</h2><ul class="more">{links}</ul><div class="cta">', 1)
    area_links = {}
    for area in AREAS:
        ap = area_page(area, shows, today_d)
        if ap and slug(area) not in by_city and slug(area) not in {slug(c) for c in by_city}:
            out[ap[0] + "index.html"] = ap[1]
            area_links.setdefault(AREAS[area][0], []).append(area)
    for metro, areas in area_links.items():  # link them from the metro page
        key = f"{slug(metro)}/index.html"
        links = "".join(f'<li><a href="/{slug(a)}/">{esc(a)}</a></li>' for a in areas)
        out[key] = out[key].replace('<div class="cta">', f'<h2>Nearby towns</h2><ul class="more">{links}</ul><div class="cta">', 1)
    out["cities/index.html"] = cities_page({c: len(g) for c, g in by_city.items() if c != "Unknown"})
    out["about/index.html"] = about_page(events, shows, by_city, today_d)
    ins = insights_page(shows, venues, today_d)
    if ins:
        out["insights/index.html"] = ins

    # films in cinemas (data/movies.json): a page per film per city, a page per city, and one for all of them
    try:
        film_list = json.loads((root / "data" / "movies.json").read_text()).get("movies", [])
    except (OSError, ValueError):
        film_list = []
    out.update(seo_movies.write_pages(film_list, str(today)[:10], {
        "page": page, "esc": esc, "slug": slug, "clip": clip, "img_tag": img_tag, "thumb": thumb, "faq_html": faq_html,
        "faq_ld": faq_ld, "breadcrumb_ld": breadcrumb_ld, "SITE": SITE}))
    for mcity in {m["city"] for m in film_list}:  # link each city's movies from its live-shows page
        key = f"{slug(mcity)}/index.html"
        if key in out and f"movies/{slug(mcity)}/index.html" in out:
            out[key] = out[key].replace('<div class="cta">', f'<p class="upd"><a href="/movies/{slug(mcity)}/">Movies showing in {esc(mcity)}</a></p><div class="cta">', 1)

    thin = thin_hubs(out)
    for p_ in thin:
        out[p_] = noindex(out[p_])
    lastmod = real_lastmod(root, out, str(today)[:10])
    urls = [("", "1.0"), ("cities/", "0.7"), ("about/", "0.5")] + [(p[:-len("index.html")], sitemap_priority(p)) for p in sorted(out)
                                                                     if not p.startswith(("cities/", "about/")) and p not in thin]
    sitemap = ['<?xml version="1.0" encoding="UTF-8"?>', '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    sitemap += [f"<url><loc>{SITE}/{u}</loc><lastmod>{lastmod.get(u, today)}</lastmod><priority>{pr}</priority></url>" for u, pr in urls]
    sitemap.append("</urlset>")
    # The same URLs again, one file per kind of page, to submit to Search Console beside sitemap.xml: its report then
    # says how many of each kind Google has indexed (shows, movies, artists, cities and the rest).
    kinds = {"shows": ("shows/",), "movies": ("movies/",), "artists": ("artists/", "tour/")}
    def kind_of(u):
        return next((k for k, pre in kinds.items() if u.startswith(pre)), "pages")
    by_kind = defaultdict(list)
    for u, pr in urls:
        by_kind[kind_of(u)].append(f"<url><loc>{SITE}/{u}</loc><lastmod>{lastmod.get(u, today)}</lastmod><priority>{pr}</priority></url>")
    part_files = {f"sitemap-{k}.xml": "\n".join([sitemap[0], sitemap[1], *v, "</urlset>"]) + "\n" for k, v in by_kind.items()}
    out_files = {"sitemap.xml": "\n".join(sitemap) + "\n", **part_files,
                 "robots.txt": robots_txt(), "llms.txt": llms_txt(events, shows, by_city, today_d, set(out))}
    inject_home_intro(root, len(shows), len(by_city) - ("Unknown" in by_city), seller_names(events), today_d)

    manifest_path = root / MANIFEST
    old = set(json.loads(manifest_path.read_text())) if manifest_path.exists() else set()
    written = set()
    for rel, content in {**out, **out_files}.items():
        f = root / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        if not f.exists() or f.read_text() != content:
            f.write_text(content)
        written.add(rel)
    kept = keep_ended_pages(root, old, written, {s.id for s in shows}, str(today)[:10])
    written |= kept
    written |= keep_moved_pages(root, old, written, {s.id: s.path for s in shows}, str(today)[:10])
    for rel in old - written:  # shows and cities that have gone
        (root / rel).unlink(missing_ok=True)
        folder = (root / rel).parent
        while folder != root and folder.exists() and not any(folder.iterdir()):
            folder.rmdir()
            folder = folder.parent
    manifest_path.write_text(json.dumps(sorted(written), indent=0) + "\n")
    return len(shows), len(by_city)
