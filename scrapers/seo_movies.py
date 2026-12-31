"""
Search pages for films in cinemas (data/movies.json), written alongside the show pages by seo.write():

  movies/                         every city with films, and what's most popular
  movies/<city>/                  now showing and coming soon in a city
  movies/<city>/<film>/           one film in one city: details, where to book, other cities

A film's page goes when no platform lists it in that city any more (seo.write removes pages it didn't write).
"""

import re
from collections import defaultdict
from datetime import date

PLATFORM_ORDER = ("District", "BookMyShow")


def film_slug(m, slug):
    return slug(m["title"]) or m["key"]


def runtime_text(minutes):
    if not minutes:
        return ""
    h, m = divmod(int(minutes), 60)
    return f"{h}h {m}m" if h else f"{m}m"


def iso_duration(minutes):
    if not minutes:
        return None
    h, m = divmod(int(minutes), 60)
    return f"PT{h}H{m}M" if h else f"PT{m}M"


def nice_date(iso):
    d = date.fromisoformat(iso)
    return f"{d.strftime('%a')} {d.day} {d.strftime('%b')} {d.year}"


def status(m, today):
    if m.get("release") and m["release"] > today:
        return f"Releasing {nice_date(m['release'])}"
    if m.get("release"):
        return f"In cinemas since {nice_date(m['release'])}"
    return "In cinemas now"


def langs_text(m):
    return ", ".join(m.get("lang") or [])


def platforms(m):
    """The sites selling a film, in an order that gives each half the films: neither is always first."""
    links = m.get("links", {})
    order = [p for p in PLATFORM_ORDER if p in links] + [p for p in links if p not in PLATFORM_ORDER]
    if len(order) > 1 and sum(map(ord, m.get("key", ""))) % 2:
        order = order[1:] + order[:1]
    return order


def film_faq(m, city, today):
    t = m["title"]
    qa = []
    where = " and ".join(platforms(m)) or "the ticketing sites"
    soon = m.get("release") and m["release"] > today
    qa.append((f"Is {t} showing in {city}?",
               f"{t} releases in {city} on {nice_date(m['release'])}; advance booking is open on {where}." if soon
               else f"Yes. {t} is showing in cinemas in {city}. Book tickets on {where}."))
    if m.get("lang"):
        qa.append((f"What languages is {t} in?", f"{t} is showing in {langs_text(m)} in {city}."))
    if m.get("runtime"):
        qa.append((f"How long is {t}?", f"{t} runs for {runtime_text(m['runtime'])}."))
    if m.get("cert"):
        qa.append((f"What is {t} rated?", f"{t} is certified {m['cert']}."))
    if m.get("formats") and len(m["formats"]) > 1:
        qa.append((f"Is {t} showing in IMAX or 3D?", f"In {city}, {t} is showing in {', '.join(m['formats'])}."))
    return qa


def write_pages(movies, today, h):
    """h: the helpers from seo.py (page, esc, slug, clip, img_tag, faq_html, faq_ld, breadcrumb_ld, SITE).
    Returns {path: html}."""
    page, esc, slug, clip = h["page"], h["esc"], h["slug"], h["clip"]
    out = {}
    by_city = defaultdict(list)
    for m in movies:
        by_city[m["city"]].append(m)
    by_film = defaultdict(list)  # the same film in other cities
    for m in movies:
        by_film[m["key"]].append(m)

    for city, films in by_city.items():
        cslug = slug(city)
        for m in films:
            fpath = f"movies/{cslug}/{film_slug(m, slug)}/"
            book = "".join(f'<a class="btn{"" if i == 0 else " alt"}" data-ticket="{esc(p)}" href="{esc(m["links"][p])}" target="_blank" rel="noopener nofollow">Book on {esc(p)}</a>'
                           for i, p in enumerate(platforms(m)))
            facts = " · ".join(x for x in [m.get("cert"), langs_text(m), runtime_text(m.get("runtime"))] if x)
            st = m.get("showtimes") or {}
            on_district = ""
            if st.get("shows") and st.get("date", "") >= today and "District" in m.get("links", {}):
                day = "today" if st["date"] == today else f"on {nice_date(st['date'])}"
                on_district = (f"On District {day}: {st['shows']} show{'s' if st['shows'] > 1 else ''} at {st['cinemas']} "
                               f"cinema{'s' if st['cinemas'] > 1 else ''}" + (f", tickets from ₹{int(st['from']):,}" if st.get("from") else "") + ".")
            tags = "".join(f'<span class="tag">{esc(g)}</span>' for g in (m.get("genres") or [])[:4])
            others = sorted((o for o in by_film[m["key"]] if o["city"] != city), key=lambda o: o["city"])
            elsewhere = "".join(f'<li><a href="/movies/{slug(o["city"])}/{film_slug(o, slug)}/">{esc(o["title"])} in {esc(o["city"])}</a></li>' for o in others[:20])
            more = [o for o in films if o["key"] != m["key"]][:8]
            more_html = "".join(f'<li><a href="/movies/{cslug}/{film_slug(o, slug)}/">{esc(o["title"])}</a> <small>{esc(status(o, today))}</small></li>' for o in more)
            trailer = f'<p class="upd"><a href="https://www.youtube.com/watch?v={esc(m["trailer"])}" target="_blank" rel="noopener nofollow">Watch the trailer</a></p>' if m.get("trailer") else ""
            qa = film_faq(m, city, today)
            body = f"""<p class="crumbs"><a href="/">Home</a> › <a href="/movies/">Movies</a> › <a href="/movies/{cslug}/">{esc(city)}</a></p>
<article>
{h['img_tag'](m.get('cover') or m.get('image'), 800, 'class="poster" width="800" height="450" ', esc(m['title']), "eager") if (m.get('cover') or m.get('image')) else ''}
<h1>{esc(m['title'])} <small>movie tickets in {esc(city)}</small></h1>
<p class="meta">{esc(status(m, today))}{' · ' + esc(facts) if facts else ''}</p>
<div class="tags">{tags}</div>
{f'<p class="lead">{esc(on_district)}</p>' if on_district else ''}
{f'<p class="lead">{esc(m["about"])}</p>' if m.get('about') else ''}
{trailer}
<div class="cta">{book}
<a class="btn alt" href="/?city={esc(cslug)}&amp;tab=movies">All movies in {esc(city)}</a></div>
{h['faq_html'](qa, f"Questions about {m['title']}")}
</article>
{f'<h2>Also showing in</h2><ul class="more">{elsewhere}</ul>' if elsewhere else ''}
{f'<h2>More movies in {esc(city)}</h2><ul class="more">{more_html}</ul>' if more_html else ''}"""
            ld = {"@context": "https://schema.org", "@type": "Movie", "name": m["title"], "url": f"{h['SITE']}/{fpath}"}
            for k, v in (("image", m.get("image")), ("description", m.get("about")), ("contentRating", m.get("cert")),
                         ("duration", iso_duration(m.get("runtime"))), ("datePublished", m.get("release"))):
                if v:
                    ld[k] = v
            if m.get("genres"):
                ld["genre"] = m["genres"]
            if m.get("lang"):
                ld["inLanguage"] = m["lang"]
            crumbs = h["breadcrumb_ld"]([("Home", ""), ("Movies", "movies/"), (city, f"movies/{cslug}/"), (m["title"], fpath)])
            lang1 = f" ({m['lang'][0]})" if m.get("lang") and len(m["lang"]) == 1 else ""
            title = f"{clip(m['title'], 50)}{lang1} movie tickets in {city} | gigsnshows"
            desc = (f"{m['title']}{lang1} in {city}: {status(m, today).lower()}"
                    + (f", {facts}" if facts else "") + f". Book on {' or '.join(platforms(m))}. "
                    + (m["about"][:80].rsplit(" ", 1)[0] + "…" if m.get("about") else ""))
            out[fpath + "index.html"] = page(title, clip(desc, 158), fpath, body, image=m.get("cover") or m.get("image"),
                                             ld=[ld, crumbs, h["faq_ld"](qa)], count_city=cslug)

        now = [m for m in films if not (m.get("release") and m["release"] > today)]
        soon = sorted((m for m in films if m.get("release") and m["release"] > today), key=lambda m: m["release"])
        li = lambda ms: "".join(  # noqa: E731
            f'<li>{h["thumb"](m.get("image"))}<div><a class="t" href="/movies/{cslug}/{film_slug(m, slug)}/">{esc(m["title"])}</a>'
            f'<p>{esc(" · ".join(x for x in [m.get("cert"), langs_text(m), status(m, today)] if x))}</p></div></li>' for m in ms)
        langs = defaultdict(int)
        for m in films:
            for l_ in m.get("lang") or []:
                langs[l_] += 1
        top_langs = ", ".join(f"{l_} ({n})" for l_, n in sorted(langs.items(), key=lambda x: -x[1])[:6])
        body = f"""<p class="crumbs"><a href="/">Home</a> › <a href="/movies/">Movies</a> › {esc(city)}</p>
<h1>Movies in {esc(city)}</h1>
<p class="lead">{len(now)} films showing in cinemas in {esc(city)}{f" and {len(soon)} coming soon" if soon else ""}, from District and BookMyShow.{f" By language: {esc(top_langs)}." if top_langs else ""}</p>
<h2>Now showing</h2><ul class="list">{li(now)}</ul>
{f'<h2>Coming soon</h2><ul class="list">{li(soon)}</ul>' if soon else ''}
<div class="cta"><a class="btn" href="/?city={esc(cslug)}&amp;tab=movies">Open movies in the app</a> <a class="btn alt" href="/{cslug}/">Live shows in {esc(city)}</a></div>"""
        names = ", ".join(m["title"] for m in now[:4])
        out[f"movies/{cslug}/index.html"] = page(
            f"Movies in {city} now showing: {len(now)} films, book tickets | gigsnshows",
            clip(f"{len(now)} movies showing in {city}: {names}. Languages, certificates and where to book on District and BookMyShow.", 158),
            f"movies/{cslug}/", body,
            ld=[h["breadcrumb_ld"]([("Home", ""), ("Movies", "movies/"), (city, f"movies/{cslug}/")])], count_city=cslug)

    if by_city:
        ranked = sorted(by_city.items(), key=lambda x: (-len(x[1]), x[0]))
        cities = "".join(f'<li><a href="/movies/{slug(c)}/">Movies in {esc(c)}</a> <small>{len(fs)} films</small></li>' for c, fs in ranked)
        popular = sorted(by_film.values(), key=lambda g: -len(g))[:12]
        pop = "".join(f'<li>{esc(g[0]["title"])}: ' + ", ".join(f'<a href="/movies/{slug(m["city"])}/{film_slug(m, slug)}/">{esc(m["city"])}</a>' for m in sorted(g, key=lambda m: m["city"])[:8]) + "</li>" for g in popular)
        body = f"""<p class="crumbs"><a href="/">Home</a> › Movies</p>
<h1>Movies in cinemas across India</h1>
<p class="lead">What's showing in {len(by_city)} cities, from District and BookMyShow, with where to book.</p>
<h2>By city</h2><ul class="cities">{cities}</ul>
<h2>Showing in the most cities</h2><ul class="more">{pop}</ul>"""
        out["movies/index.html"] = page("Movies in cinemas now: what's showing in your city | gigsnshows",
                                        f"Movies showing across {len(by_city)} Indian cities, with languages, certificates and where to book on District and BookMyShow.",
                                        "movies/", body, ld=[
                                            {"@context": "https://schema.org", "@type": "CollectionPage", "name": "Movies in cinemas across India", "url": f"{h['SITE']}/movies/",
                                             "mainEntity": {"@type": "ItemList", "numberOfItems": len(ranked),
                                                            "itemListElement": [{"@type": "ListItem", "position": i + 1, "name": f"Movies in {c}", "url": f"{h['SITE']}/movies/{slug(c)}/"}
                                                                                for i, (c, _) in enumerate(ranked)]}},
                                            h["breadcrumb_ld"]([("Home", ""), ("Movies", "movies/")])])
    return out
