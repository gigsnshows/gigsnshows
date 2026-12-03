"""
Movies in cinemas, city by city, from District and BookMyShow, into data/movies.json.

Movies aren't dated shows: a film runs every day for weeks at dozens of cinemas. So they're kept apart from
events.json, one entry per film per city, with a link to each platform that sells it ("one movie, shown once").

District is read first (the server): its city page (/movies/<city>-movie-tickets) embeds every film now showing or
open for advance booking, with genres, languages, certificate, running time, release date, description, trailer and
posters. BookMyShow (the Mac) adds its link to the same films, and any film District doesn't have.

The same film on both is matched by title, ignoring case, punctuation and format notes ("Avengers: Doomsday" and
"Avengers: Doomsday (IMAX 3D)" are one film).

Each run replaces a platform's films for each city it read: a film it no longer lists loses that platform's link,
and a film no platform lists any more goes. A short read (well under what the platform listed last time) only adds.
"""

import json
import re
from datetime import date, datetime, timezone
from pathlib import Path

from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "data" / "movies.json"
FRESH = ROOT / "data" / ".movies-fresh.json"  # this machine's latest reads, kept for --remerge (not committed)
SHORT_SHARE = 0.5

FORMAT_NOTE = re.compile(r"\s*[\(\[][^\)\]]*[\)\]]\s*")  # "(IMAX 3D)", "[Hindi]"


def movie_key(title):
    t = FORMAT_NOTE.sub(" ", title or "").lower()
    return re.sub(r"[^a-z0-9]", "", t)


def slug(text):
    return re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")


# ---------------------------------------------------------------- District

def _next_data(html):
    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.S)
    return json.loads(m.group(1)) if m else None


def _iso(epoch):
    try:
        return datetime.fromtimestamp(int(epoch), timezone.utc).date().isoformat()
    except (TypeError, ValueError):
        return None


def parse_district(html, city):
    """Films on a District city page, most popular first: [{key, title, image, cover, cert, lang, formats, genres,
    runtime, release, about, trailer, url}]."""
    data = _next_data(html)
    if not data:
        return []
    rails = (((data.get("props") or {}).get("pageProps") or {}).get("data") or {}).get("serverState", {}).get("EDSResponse", {}).get("rails") or []
    # the page's own links to each film in this city (the embedded data carries no URL)
    urls = {m.group(2): "https://www.district.in" + m.group(1)
            for m in re.finditer(r'href="(/movies/[a-z0-9-]+-movie-tickets-in-[a-z0-9-]+-MV(\d+))"', html)}
    out, seen = [], set()
    for rail in sorted(rails, key=lambda r: -len(r.get("items") or [])):  # the full "now showing" rail first, featured after
        for item in rail.get("items") or []:
            m = ((item.get("ItemDetails") or {}).get("MovieData")) or {}
            mid, name = str(m.get("movie_id") or ""), (m.get("name") or "").strip()
            if not mid or not name or mid in seen:
                continue
            seen.add(mid)
            variants = m.get("movie_variants") or []
            langs = list(dict.fromkeys(v.get("language") for v in variants if v.get("language")))
            formats = list(dict.fromkeys(v.get("format") for v in variants if v.get("format")))
            video = m.get("video_data") or {}
            out.append({
                "key": movie_key(name), "title": name,
                "image": m.get("image"), "cover": video.get("thumbnail") or None,
                "cert": m.get("censor") or None, "lang": langs, "formats": formats,
                "genres": [g for g in (m.get("genres") or []) if g],
                "runtime": m.get("Duration") or None, "release": _iso(m.get("release_date")),
                "about": (m.get("description") or "").strip() or None,
                "trailer": video.get("url") or None,
                "url": urls.get(mid) or f"https://www.district.in/movies/{slug(name)}-movie-tickets-in-{city}-MV{mid}",
            })
    return out


def parse_district_showtimes(html):
    """A District film page in one city: its shows on the first date it has them (today, or the release date for a
    film opening soon), the cinemas showing it then, and the lowest ticket price. None if the page has no sessions."""
    data = _next_data(html)
    if not data:
        return None
    sessions = ((((data.get("props") or {}).get("pageProps") or {}).get("data") or {}).get("serverState") or {}).get("movieSessions") or {}
    for m in sessions.values():
        cinemas = [c for c in (m.get("arrangedSessions") or []) if c.get("sessions")]
        if not cinemas:
            continue
        meta = m.get("meta") or {}
        prices = [a.get("price") for c in cinemas for x in c["sessions"] for a in (x.get("areas") or []) if a.get("price")]
        low = meta.get("minTicketPrice") or (min(prices) if prices else None)
        return {"date": meta.get("selectedShowDate") or cinemas[0]["sessions"][0].get("showDate"),
                "shows": sum(len(c["sessions"]) for c in cinemas), "cinemas": len(cinemas),
                "from": int(low) if low else None}
    return None


def add_district_showtimes(films, get_html, delay=0):
    """Read each District film's own page for its shows and lowest price (films keep these as "showtimes")."""
    got = 0
    for f in films:
        html = get_html(f["url"], False, 0, delay=delay)
        st = parse_district_showtimes(html) if html else None
        if st:
            f["showtimes"] = st
            got += 1
    return got


# ---------------------------------------------------------------- BookMyShow

CERT = re.compile(r"^(U|UA|A|S|U/A|UA\d+\+|A\d+\+)$")


def _bms_poster(src):
    """BookMyShow's card image has a rating badge drawn in; the same poster without it."""
    m = re.search(r"/(et\d+-[a-z0-9]+-portrait\.jpg)", src or "")
    return f"https://assets-in.bmscdn.com/discovery-catalog/events/tr:w-400,h-600/{m.group(1)}" if m else (src or None)


def parse_bms(html, city):
    """Films on BookMyShow's explore/movies-<city> page (as rendered): [{key, title, image, cert, lang, url}]."""
    soup = BeautifulSoup(html, "lxml")
    out, seen = [], set()
    for a in soup.select('a[href*="/movies/"]'):
        href = a.get("href", "")
        m = re.search(r"/movies/[a-z0-9-]+/[a-z0-9-]+/(ET\d+)", href)
        if not m or m.group(1) in seen:
            continue
        img = a.find("img")
        lines = [d.get_text(" ", strip=True) for d in a.find_all("div") if not d.find("div") and d.get_text(strip=True)]
        title = (img.get("alt") if img else "") or (lines[0] if lines else "")
        title = title.strip()
        if not title:
            continue
        seen.add(m.group(1))
        cert = next((x for x in lines if CERT.match(x)), None)
        lang_line = next((x for x in lines if x not in (title, cert) and re.match(r"^[A-Z][a-z]+(, [A-Z][a-z]+)*$", x)), "")
        out.append({
            "key": movie_key(title), "title": FORMAT_NOTE.sub(" ", title).strip(),
            "image": _bms_poster(img.get("src") if img else None), "cert": cert,
            "lang": [x.strip() for x in lang_line.split(",") if x.strip()],
            "url": href if href.startswith("http") else "https://in.bookmyshow.com" + href,
        })
    return out


PARSERS = {"district_movies": parse_district, "bms_movies": parse_bms}
RICH = ("cover", "formats", "genres", "runtime", "release", "about", "trailer", "showtimes")  # only District states these


# ---------------------------------------------------------------- merging

def load():
    try:
        return json.loads(OUT.read_text())
    except (OSError, ValueError):
        return {"movies": []}


def _same_film(movies, city, f, source):
    """The film under a longer or shorter name on the other platform: BookMyShow's "Bala 369" is District's
    "Bala 369: Atajani Kaanche". Matched only when one title is the other's opening words followed by a subtitle
    (":", " - "), they share a language where both state one, and the existing entry isn't on this platform yet."""
    t = (f.get("title") or "").lower()
    for (c, key), m in movies.items():
        if c != city or source in m["sources"] or key == f["key"]:
            continue
        o = (m.get("title") or "").lower()
        short, long_ = (t, o) if len(t) < len(o) else (o, t)
        if len(short) < 4 or not re.match(re.escape(short) + r"\s*(?::|-|–)\s*\S", long_):
            continue
        if f.get("lang") and m.get("lang") and not set(f["lang"]) & set(m["lang"]):
            continue
        return m
    return None


def apply(current, reads, today=None):
    """Fold this run's reads into the published list. reads: {source: {city: [films]}} for each city read."""
    today = today or date.today().isoformat()
    movies = {(m["city"], m["key"]): m for m in current.get("movies", [])}
    report = {}
    for source, cities in reads.items():
        for city, films in cities.items():
            had = [m for m in movies.values() if m["city"] == city and source in m["sources"]]
            short = len(had) >= 6 and len(films) < SHORT_SHARE * len(had)
            keys = {f["key"] for f in films}
            if not short:  # a full read: the platform's films here are exactly these
                for m in had:
                    if m["key"] not in keys:
                        m["sources"].remove(source)
                        m["links"].pop(source, None)
            for rank, f in enumerate(films):
                m = movies.get((city, f["key"]))
                alt = _same_film(movies, city, f, source)
                if alt and (m is None or m["sources"] == [source]):
                    if m is not None:  # an earlier run listed it separately: fold it in
                        movies.pop((city, f["key"]))
                    m = alt
                if m is None:
                    m = movies[(city, f["key"])] = {
                        "id": f"{slug(city)}-{f['key']}", "city": city, "key": f["key"], "title": f["title"],
                        "sources": [], "links": {}, "rank": {}}
                if source == "District" or not m.get("image"):
                    for k in ("image", "cert") if source != "District" and "District" in m["sources"] else ("title", "image", "cert"):
                        if f.get(k):
                            m[k] = f[k]
                for k in RICH:
                    if f.get(k):
                        m[k] = f[k]
                m["lang"] = list(dict.fromkeys((m.get("lang") or []) + (f.get("lang") or [])))
                if source not in m["sources"]:
                    m["sources"].append(source)
                m["links"][source] = f["url"]
                m["rank"][source] = rank
                m["seen"] = today
            report[(source, city)] = (len(films), len(had), short)
    kept = [m for m in movies.values() if m["sources"]]
    # most popular first: District's order where it lists the film, else BookMyShow's
    kept.sort(key=lambda m: (m["city"], min(m["rank"].get("District", 999), 500 + m["rank"].get("BookMyShow", 499))))
    return {"updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "movies": kept}, report


def city_languages(city, most=6):
    """The languages films are showing in, in this city, most films first (from what District listed last time),
    as BookMyShow names them in its language filter: ["hindi", "english", "tamil"]. Only languages with 2+ films."""
    counts = {}
    for m in load().get("movies", []):
        if m["city"] == city and "District" in m.get("sources", []):
            for l_ in m.get("lang") or []:
                counts[l_] = counts.get(l_, 0) + 1
    return [l_.lower() for l_, n in sorted(counts.items(), key=lambda x: -x[1]) if n >= 2][:most]


def read_sources(sources, where, get_html, only=None, set_proxy=None):
    """Read every movie source this machine handles: {source name: {city: [films]}} (cities that came back empty are
    left out, so an empty or blocked page never clears a city)."""
    reads = {}
    for src in sources:
        if not src.get("movies"):
            continue
        if only and only.lower() not in src["name"].lower():
            continue
        runs_on = src.get("runs_on", ["aws"])
        proxy = None
        if where == "proxy" and src.get("proxy"):
            import os
            proxy = os.environ.get(src["proxy"])
            if not proxy:
                continue
            every = src.get("proxy_every_hours")  # films change slowly: through the paid proxy, read them less often
            # (keyed ".live": the proxy's trial runs, which published nothing, had used up the daily slot of 3 Dec)
            if every and not only and not _due(src["name"] + ".live", every):
                print(f"\n{src['name']}  (read through the proxy at most every {every} hours; not due yet)")
                continue
        elif not only and where not in runs_on:
            print(f"\n{src['name']}  (skipped here on {where}; read on {' and '.join(runs_on)})")
            continue
        every = src.get("showtimes_every_hours")  # each film's own page, for its shows and prices: a slower read, once a day
        showtimes = bool(every) and (bool(only) or _due(src["name"] + " showtimes", every))
        print(f"\n{src['name']}  (movies{', with showtimes' if showtimes else ''})")
        parse = PARSERS[src["parser"]]
        platform = src.get("platform", src["name"])
        if set_proxy:
            set_proxy(proxy)
        try:
            for city, city_slug in src["cities"].items():
                url = src["url"].format(city=city_slug)
                html = get_html(url, src.get("render", False), src.get("wait_ms", 2500), delay=src.get("crawl_delay", 0))
                films = parse(html, city_slug) if html else []
                if src.get("language_pages"):  # BookMyShow's city page shows ~16-20 films; its language pages show the rest
                    seen = {f["url"] for f in films}
                    for lang in city_languages(city, src["language_pages"]):
                        lhtml = get_html(f"{url}?languages={lang}", src.get("render", False), src.get("wait_ms", 2500),
                                         delay=src.get("crawl_delay", 0))
                        more = [f for f in (parse(lhtml, city_slug) if lhtml else []) if f["url"] not in seen]
                        seen |= {f["url"] for f in more}
                        films += more
                if films and showtimes:
                    n = add_district_showtimes(films, get_html, src.get("crawl_delay", 0))
                    print(f"  {city}: {len(films)} films, showtimes for {n}")
                else:
                    print(f"  {city}: {len(films)} films")
                if films:
                    reads.setdefault(platform, {})[city] = films
        finally:
            if set_proxy:
                set_proxy(None)
    return reads


LAST_READ = Path.home() / ".gns-last-read.json"  # when this machine last read each source (for proxy_every_hours)


def _due(name, hours, now=None):
    now = now or datetime.now(timezone.utc)
    try:
        last = json.loads(LAST_READ.read_text())
    except (OSError, ValueError):
        last = {}
    if name in last and (now - datetime.fromisoformat(last[name])).total_seconds() < hours * 3600 - 1800:
        return False
    last[name] = now.isoformat(timespec="seconds")
    try:
        LAST_READ.write_text(json.dumps(last))
    except OSError:
        pass
    return True


def run(sources, where, get_html, dry_run=False, remerge=False, only=None, set_proxy=None):
    if remerge:
        try:
            reads = json.loads(FRESH.read_text())
        except (OSError, ValueError):
            return
    else:
        reads = read_sources(sources, where, get_html, only, set_proxy)
        if not reads:
            return
        if dry_run:
            print("\nMovies (dry run): " + ", ".join(f"{s} {sum(len(v) for v in c.values())} films in {len(c)} cities" for s, c in reads.items()))
            return reads
        FRESH.write_text(json.dumps(reads, ensure_ascii=False))
    published, report = apply(load(), reads)
    for (source, city), (got, had, short) in sorted(report.items()):
        if short:
            print(f"  {source} {city}: {got} films, well under the {had} last time; keeping the others too")
    OUT.write_text(json.dumps(published, ensure_ascii=False, indent=1))
    cities = len({m["city"] for m in published["movies"]})
    print(f"\nMovies: {len(published['movies'])} films across {cities} cities -> {OUT.relative_to(ROOT)}")
    return reads
