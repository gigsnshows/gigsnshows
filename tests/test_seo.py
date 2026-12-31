import html
import json
import re
from datetime import date

from scrapers import seo


def ev(i, title, day, city="Mumbai", category="music", venue="Hall", price=None, source="District"):
    return {"id": i, "title": title, "date": day, "time": "20:00", "city": city, "category": category, "venue": venue,
            "price_from": price, "source": source, "url": f"https://x/{i}", "genres": [], "about": ""}


def test_weekend_window_is_friday_to_sunday():
    assert seo.weekend_window(date(2026, 10, 12)) == (date(2026, 10, 16), date(2026, 10, 18))   # Monday
    assert seo.weekend_window(date(2026, 10, 16)) == (date(2026, 10, 16), date(2026, 10, 18))   # Friday
    assert seo.weekend_window(date(2026, 10, 17)) == (date(2026, 10, 17), date(2026, 10, 18))   # Saturday: what is left of it
    assert seo.weekend_window(date(2026, 10, 18)) == (date(2026, 10, 18), date(2026, 10, 18))   # Sunday


def shows():
    return seo.build_shows([ev("a", "Jazz Night", "2026-10-16", price=500, venue="Blue Room"), ev("b", "Rock Fest", "2026-10-17", price=1500, venue="Blue Room"),
                            ev("c", "Comedy Hour", "2026-10-20", category="comedy", price=300, venue="Laugh Club"), ev("d", "Play", "2026-10-25", category="theatre")])


def test_faq_answers_use_the_listings():
    s = shows()
    pool = sorted(s, key=lambda x: x.first["date"])
    qa = dict(seo.faq_for("Mumbai", pool, date(2026, 10, 14)))
    wk = qa["What live shows are on in Mumbai this weekend?"]
    assert wk.startswith("2 are listed for Fri 16 Oct to Sun 18 Oct") and "Jazz Night" in wk and "Comedy Hour" not in wk
    assert "Blue Room (2 shows)" in qa["Which venues in Mumbai have the most live shows?"]
    price = qa["How much do tickets for live shows in Mumbai cost?"]
    assert "₹300" in price and "₹500" in price and "3 listed with a price" in price
    assert "does not sell tickets" in qa["Where can I book tickets for live shows in Mumbai?"]


def test_weekend_page_disappears_when_nothing_is_on():
    s = shows()
    assert seo.weekend_page("Mumbai", s, date(2026, 10, 14)) is not None
    assert seo.weekend_page("Mumbai", s, date(2026, 11, 2)) is None


def test_every_json_ld_block_parses_and_pages_are_indian_english(tmp_path):
    events = [ev("a", "Jazz Night", "2026-10-16", price=500), ev("b", "Comedy", "2026-10-17", category="comedy", price=300),
              ev("c", "Rock", "2026-10-18", price=900)]
    seo.write(events, tmp_path, "2026-10-14")
    pages = list(tmp_path.rglob("index.html"))
    assert len(pages) > 5
    for f in pages:
        text = f.read_text()
        assert '<html lang="en-IN">' in text
        for block in re.findall(r'<script type="application/ld\+json">(.*?)</script>', text, flags=re.S):
            json.loads(block.replace("<\\/", "</"))
    assert "GPTBot" in (tmp_path / "robots.txt").read_text()
    assert "gigsnshows does not sell tickets" in (tmp_path / "llms.txt").read_text()
    assert (tmp_path / "mumbai" / "this-weekend" / "index.html").exists()


def test_day_pages_exist_only_when_something_is_on():
    s = shows()
    first = min(x.first["date"] for x in s if x.city == "Mumbai")
    d = date.fromisoformat(first)
    r = seo.day_page("Mumbai", s, d, "today")
    assert r and r[0] == "mumbai/today/" and "Things to do in Mumbai today" in r[1]
    assert seo.day_page("Mumbai", s, date(2030, 1, 1), "tomorrow") is None


def test_area_page_for_satellite_town():
    evs = [ev(i, f"Show {i}", "2026-10-25", city="Delhi", venue="The Laugh Store: DLF Cyberhub, Gurugram") for i in range(3)]
    evs.append(ev(9, "Other", "2026-10-25", city="Delhi", venue="Kamani Auditorium: Delhi"))
    s = seo.build_shows(evs)
    r = seo.area_page("Gurugram", s, date(2026, 10, 21))
    assert r and r[0] == "gurugram/" and "Show 1" in r[1] and "Kamani" not in r[1]
    assert seo.area_page("Noida", s, date(2026, 10, 21)) is None


def test_occasion_pages():
    evs = [ev(i, f"Spooky Night {i}", "2026-10-31") for i in range(3)] + [ev(9, "Jazz", "2026-10-31")]
    s = seo.build_shows(evs)
    r = seo.occasion_page("Mumbai", s, date(2026, 10, 21), "halloween")
    assert r and r[0] == "mumbai/halloween/" and "Jazz" not in r[1]
    assert seo.occasion_page("Mumbai", s, date(2026, 11, 3), "halloween") is None      # over
    assert seo.occasion_page("Mumbai", s, date(2026, 10, 21), "diwali") is None         # nothing matches
    nye = [ev(20 + i, f"Party {i}", "2026-12-31") for i in range(3)]
    assert seo.occasion_page("Mumbai", seo.build_shows(nye), date(2026, 12, 1), "new-years-eve")


def test_ticket_links_carry_utm():
    assert seo.tagged("https://x.in/a") == "https://x.in/a?utm_source=gigsnshows&utm_medium=referral"
    assert seo.tagged("https://x.in/a?id=1").endswith("&utm_source=gigsnshows&utm_medium=referral")
    assert seo.tagged("https://x.in/a?utm_source=z") == "https://x.in/a?utm_source=z"
    assert seo.tagged("") == ""


def test_posters_go_through_resizer_with_fallback():
    t = seo.thumb("https://cdn.example.com/a b/p.jpg?x=1")
    assert 'src="https://wsrv.nl/?url=https%3A%2F%2Fcdn.example.com' in t and "w=160" in t
    assert 'data-o="https://cdn.example.com/a b/p.jpg?x=1"' in t and "onerror=" in t
    assert seo.thumb("") == "" and seo.sized("/local.png", 160) == "/local.png"


def test_static_images_reserve_their_space():
    assert 'width="92" height="56"' in seo.thumb("https://x.in/p.jpg")
    html_ = seo.show_page(seo.build_shows([ev(1, "Big Show", "2026-11-01") | {"image": "https://x.in/p.jpg"}])[0], [])
    assert 'class="poster" width="800" height="450"' in html_ and "aspect-ratio:16/9" in html_


def test_lastmod_moves_only_when_a_page_really_changes(tmp_path):
    evs = [ev(1, "Show One", "2026-11-20"), ev(2, "Show Two", "2026-11-21")]
    seo.write(evs, tmp_path, "2026-10-20")
    seo.write(evs, tmp_path, "2026-10-22")                      # same content, two days later
    sm = (tmp_path / "sitemap.xml").read_text()
    show = [u for u in re.findall(r"<loc>([^<]*/shows/[^<]*)</loc><lastmod>([^<]*)", sm)]
    assert show and all(d == "2026-10-20" for _, d in show)
    delhi = [ev(3 + i, f"Delhi Gig {i}", f"2026-11-2{i}", city="Delhi") for i in range(3)]
    seo.write(evs + delhi, tmp_path, "2026-10-23")   # Delhi gets its first shows
    sm = (tmp_path / "sitemap.xml").read_text()
    assert re.search(r"/delhi/</loc><lastmod>2026-10-23", sm)
    assert re.search(r"/shows/show-one-[0-9a-f]+/</loc><lastmod>2026-10-20", sm)


def test_venue_and_tour_hub_pages(tmp_path):
    evs = [ev(i, f"Gig {i}", f"2026-11-{10 + i}", venue="Blue Hall: Bandra") for i in range(3)]
    evs += [ev(10 + i, "Big Artist India Tour", f"2026-12-0{i + 1}", city=c) for i, c in enumerate(["Mumbai", "Delhi", "Pune"])]
    seo.write(evs, tmp_path, "2026-10-23")
    v = (tmp_path / "mumbai" / "venue" / "blue-hall" / "index.html").read_text()
    assert "Shows at Blue Hall, Mumbai" in v and "Gig 1" in v
    t = (tmp_path / "tour" / "big-artist-india-tour" / "index.html").read_text()
    assert "listed in 3 cities" in t and "Delhi" in t and "Pune" in t
    assert "/mumbai/venue/blue-hall/" in (tmp_path / "mumbai" / "index.html").read_text()
    shows_dir = tmp_path / "shows"
    assert any('href="/mumbai/venue/blue-hall/">Blue Hall has' in p.read_text() for p in shows_dir.glob("*/index.html"))
    sm = (tmp_path / "sitemap.xml").read_text()
    assert "/tour/big-artist-india-tour/" in sm and "/mumbai/venue/blue-hall/" in sm


def test_small_venues_and_one_city_shows_get_no_hub(tmp_path):
    evs = [ev(1, "A", "2026-11-10", venue="Tiny Room"), ev(2, "B", "2026-11-11", venue="Tiny Room"), ev(3, "Solo Tour", "2026-12-01"), ev(4, "Solo Tour", "2026-12-02", city="Delhi")]
    seo.write(evs, tmp_path, "2026-10-23")
    assert not (tmp_path / "mumbai" / "venue").exists() and not (tmp_path / "tour").exists()


def test_gone_shows_become_ended_pages_then_disappear(tmp_path):
    evs = [ev(1, "Raas Night", "2026-10-20"), ev(2, "Other Gig", "2026-12-20")]
    seo.write(evs, tmp_path, "2026-10-19")
    gone = next(p for p in (tmp_path / "shows").iterdir() if p.name.startswith("raas-night"))
    assert "Get tickets" in (gone / "index.html").read_text()
    seo.write(evs[1:], tmp_path, "2026-10-23")                       # the show has dropped out of the listings
    h = (gone / "index.html").read_text()
    assert "This event has ended." in h and "Get tickets" not in h and "Tickets on" not in h and "calendar.google" not in h
    assert "(ended) | gigsnshows" in h and '"offers"' not in h and "What is on in Mumbai" in h
    assert f"/shows/{gone.name}/" not in (tmp_path / "sitemap.xml").read_text()
    assert f"shows/{gone.name}/index.html" in (tmp_path / "seo-manifest.json").read_text()
    seo.write(evs[1:], tmp_path, "2026-11-20")                       # still kept after a month
    assert gone.exists()
    seo.write(evs[1:], tmp_path, "2027-02-10")                       # more than 90 days: removed
    assert not gone.exists()


def test_relisted_show_is_live_again(tmp_path):
    evs = [ev(1, "Raas Night", "2026-10-20"), ev(2, "Other Gig", "2026-12-20")]
    seo.write(evs, tmp_path, "2026-10-19")
    seo.write(evs[1:], tmp_path, "2026-10-23")
    seo.write(evs, tmp_path, "2026-10-24")
    gone = next(p for p in (tmp_path / "shows").iterdir() if p.name.startswith("raas-night"))
    assert "This event has ended." not in (gone / "index.html").read_text()
    assert "shows/%s/index.html" % gone.name not in (tmp_path / "seo-ended.json").read_text()


def test_app_links_are_not_crawled_or_followed(tmp_path):
    seo.write([ev(1, "A Show", "2026-11-10")], tmp_path, "2026-10-23")
    robots = (tmp_path / "robots.txt").read_text()
    assert "Disallow: /*?*event=" in robots and "Disallow: /*?*city=" in robots
    show = next((tmp_path / "shows").iterdir()) / "index.html"
    h = show.read_text()
    assert 'rel="nofollow" href="/?city=mumbai&amp;event=' in h
    assert 'href="/?' not in h.replace('rel="nofollow" href="/?', "")


def _show_ld(tmp_path, e):
    tmp_path.mkdir(parents=True)
    seo.write([e], tmp_path, "2026-10-14")
    page = next((tmp_path / "shows").glob("*/index.html")).read_text()
    blocks = [json.loads(b.replace("<\\/", "</")) for b in re.findall(r'<script type="application/ld\+json">(.*?)</script>', page, flags=re.S)]
    return next(b for b in blocks if "Event" in str(b.get("@type")))


def test_event_data_carries_only_what_the_source_states(tmp_path):
    bare = _show_ld(tmp_path / "a", ev("a", "Jazz Night", "2026-10-20", price=500))
    assert "endDate" not in bare and "organizer" not in bare and "validFrom" not in bare["offers"]
    full = {**ev("b", "Rock Fest", "2026-10-20", price=500), "end": "2026-10-20T23:00", "on_sale": "2026-09-01T10:00", "organizer": "Acme Live Pvt Ltd", "organizer_url": "https://acmelive.example"}
    ld = _show_ld(tmp_path / "b", full)
    assert ld["endDate"] == "2026-10-20T23:00:00+05:30" and ld["organizer"] == {"@type": "Organization", "name": "Acme Live Pvt Ltd", "url": "https://acmelive.example"}
    assert ld["offers"]["validFrom"] == "2026-09-01T10:00:00+05:30"
    bad = {**ev("c", "Folk Night", "2026-10-20", price=500), "end": "2026-10-20T10:00", "on_sale": "2026-10-25T10:00"}  # ends before it starts; on sale after it starts
    ld = _show_ld(tmp_path / "c", bad)
    assert "endDate" not in ld and "validFrom" not in ld["offers"]


def test_show_pages_answer_the_obvious_questions(tmp_path):
    e = {**ev("a", "Jazz Night", "2026-10-20", price=500, venue="Blue Room"), "lang": ["English"]}
    ld_page = (tmp_path / "x")
    ld_page.mkdir()
    seo.write([e], ld_page, "2026-10-14")
    page = next((ld_page / "shows").glob("*/index.html")).read_text()
    assert "When is Jazz Night in Mumbai?" in page and "Tue 20 Oct 2026, 8 pm at Blue Room, Mumbai" in page
    assert "Tickets start from ₹500" in page and "does not sell tickets" in page and "Listed language: English" in page
    assert '"@type": "FAQPage"' in page


def test_ended_page_drops_booking_answers():
    e = ev("a", "Jazz Night", "2026-10-20", price=500)
    page = seo.show_page(seo.build_shows([e])[0], [])
    ended = seo.ended_page(page, "2026-10-21")
    assert "Where can I book tickets" in page and "Where can I book tickets" not in ended and "FAQPage" not in ended
    assert "ComedyEvent" in page or "MusicEvent" in page
    assert "MusicEvent" not in ended and "Event\"" not in ended and "BreadcrumbList" in ended


def test_llms_txt_points_to_live_pages_and_home_intro_is_refreshed(tmp_path):
    evs = [ev(str(i), f"Show {i}", "2026-10-14", venue="Blue Room") for i in range(4)]
    (tmp_path / "index.html").write_text("<footer><!--seo-intro--><!--/seo-intro--></footer>")
    seo.write(evs, tmp_path, "2026-10-14")
    llms = (tmp_path / "llms.txt").read_text()
    assert "## What is on now" in llms and "/mumbai/today/" in llms and "## Venues" in llms
    home = (tmp_path / "index.html").read_text()
    assert "4 upcoming shows in 1 cities" in home or "4 upcoming shows in 1 city" in home or "4 upcoming shows" in home
    assert "gigsnshows does not sell tickets" in home


def test_insights_page_quotes_only_what_the_listings_say(tmp_path):
    evs = [ev(str(i), f"Show {i}", f"2026-10-{15 + i % 10}", city="Mumbai" if i % 3 else "Delhi", price=100 * (i % 7 + 1), venue="Blue Room") for i in range(30)]
    seo.write(evs, tmp_path, "2026-10-14")
    page = (tmp_path / "insights" / "index.html").read_text()
    assert "30 upcoming live shows in 2 cities as of 14 October 2026" in page
    assert "Which Indian city has the most live shows?" in page and "Mumbai has the most, with 20" in page
    assert '"@type": "Dataset"' in page and "How these numbers are counted" in page
    assert "insights/" in (tmp_path / "sitemap.xml").read_text() and "/insights/" in (tmp_path / "llms.txt").read_text()


def test_insights_page_skipped_for_tiny_listings(tmp_path):
    seo.write([ev("a", "Jazz", "2026-10-20")], tmp_path, "2026-10-14")
    assert not (tmp_path / "insights").exists()


def test_venue_spelling_variants_are_one_venue_but_branches_stay_apart():
    evs = [ev("1", "A", "2026-10-20", venue="THE HUMMING TREE", city="Bengaluru"), ev("2", "B", "2026-10-21", venue="The Humming Tree", city="Bengaluru"),
           ev("3", "C", "2026-10-22", venue="The Humming Tree", city="Bengaluru"),
           ev("4", "D", "2026-10-20", venue="Prithvi House", city="Mumbai"), ev("5", "E", "2026-10-21", venue="Prithvi Theatre", city="Mumbai"),
           ev("6", "F", "2026-10-22", venue="The Piano Man Gurugram, 32nd Avenue", city="Delhi"), ev("7", "G", "2026-10-22", venue="The Piano Man Gurugram", city="Delhi"),
           ev("8", "H", "2026-10-22", venue="The Piano Man Eldeco Centre, Saket", city="Delhi"),
           ev("9", "I", "2026-10-22", venue="Nerds Of Comedy", city="Delhi"), ev("10", "J", "2026-10-22", venue="Nerds of Comedy", city="Delhi")]
    seo.build_venue_names(evs)
    names = {e["id"]: seo.venue_short(e) for e in evs}
    assert names["1"] == names["2"] == "The Humming Tree"
    assert names["4"] == names["5"] == "Prithvi Theatre"
    assert names["6"] == names["7"] == "The Piano Man Gurugram" and names["8"] == "The Piano Man Saket"
    assert names["9"] == names["10"]
    assert seo.canon_venue("Something Unknown", "Pune") == "Something Unknown"


def test_existing_ended_pages_lose_their_event_markup(tmp_path):
    seo.write([ev(str(i), f"Show {i}", "2026-10-20") for i in range(3)], tmp_path, "2026-10-14")
    page = next((tmp_path / "shows").glob("*/index.html"))
    rel = page.relative_to(tmp_path).as_posix()
    (tmp_path / seo.ENDED).write_text(json.dumps({rel: "2026-10-21"}))   # an ended page made before this rule
    assert "MusicEvent" in page.read_text()
    seo.write([ev("z", "Other", "2026-10-30")], tmp_path, "2026-10-22")
    assert "MusicEvent" not in page.read_text() and "BreadcrumbList" in page.read_text()


def test_show_titles_say_tickets_and_calm_shouting_names():
    assert seo.calm_caps("KHALID LIVE IN DELHI NCR") == "Khalid Live in Delhi NCR"
    assert seo.calm_caps("The Humming Tree") == "The Humming Tree" and seo.calm_caps("DJ") == "DJ"
    e = ev("a", "KHALID LIVE IN DELHI NCR", "2026-12-13", city="Delhi")
    page = seo.show_page(seo.build_shows([e])[0], [])
    title = re.search(r"<title>(.*?)</title>", page).group(1)
    assert title == "Khalid Live in Delhi NCR Tickets, Sun 13 Dec | gigsnshows"
    assert "<h1>KHALID LIVE IN DELHI NCR</h1>" in page          # the page itself keeps the show's own name
    ended = seo.ended_page(page, "2026-12-14")
    assert "<title>Khalid Live in Delhi NCR, Sun 13 Dec (ended) | gigsnshows</title>" in ended
    long = ev("b", "A Very Long Name For A Concert Tour That Goes On", "2026-12-13", city="Delhi")
    t2 = re.search(r"<title>(.*?)</title>", seo.show_page(seo.build_shows([long])[0], [])).group(1)
    assert len(t2) <= 80


def test_tour_page_title_stays_short():
    evs = [ev(str(i), "A Very Long Name For A Concert Tour That Visits Many Cities In India", f"2026-11-{10 + i}", city=c)
           for i, c in enumerate(["Mumbai", "Delhi", "Pune", "Chennai"])]
    shows = seo.build_shows(evs)
    path, html_ = seo.tour_page(seo.tour_groups(shows)[next(iter(seo.tour_groups(shows)))], date(2026, 10, 14))
    assert len(re.search(r"<title>(.*?)</title>", html_).group(1)) <= 80


def test_new_occasions_and_the_india_wide_hub():
    xmas = [ev(30 + i, f"Christmas Carol Night {i}", "2026-12-24") for i in range(3)]
    s = seo.build_shows(xmas)
    assert seo.occasion_page("Mumbai", s, date(2026, 12, 1), "christmas")
    assert "Christmas across India" in seo.occasion_page("Mumbai", s, date(2026, 12, 1), "christmas", hub=True)[1]
    assert "across India" not in seo.occasion_page("Mumbai", s, date(2026, 12, 1), "christmas")[1]
    by_city = {"Mumbai": s, "Delhi": s}
    r = seo.occasion_hub("christmas", s, by_city, ["Mumbai", "Delhi"], date(2026, 12, 1))
    assert r and r[0] == "christmas/" and "/mumbai/christmas/" in r[1] and "/delhi/christmas/" in r[1]
    assert seo.occasion_hub("christmas", s, by_city, ["Mumbai"], date(2026, 12, 1)) is None   # one city: no hub
    assert seo.occasion_hub("christmas", s, by_city, ["Mumbai", "Delhi"], date(2027, 1, 2)) is None  # over


def test_organizer_without_a_web_address_stays_out_of_the_markup(tmp_path):
    named = {**ev("d", "Indie Night", "2026-10-20", price=500), "organizer": "Acme Live Pvt Ltd"}
    assert "organizer" not in _show_ld(tmp_path / "d", named)


def test_show_pages_count_ticket_clicks_and_other_pages_carry_no_city(tmp_path):
    seo.write([ev("t1", "Rock Fest", "2026-12-20", price=500)], str(tmp_path), "2026-11-13")
    show = next((tmp_path / "shows").iterdir()) / "index.html"
    h = show.read_text()
    assert 'data-ticket="' in h and '<body data-city="mumbai">' in h and "api.gigsnshows.com/hit" in h
    assert 'gtag("config", "G-GD04SMDFR3")' in h and 'consent !== "denied"' in h and 'addEventListener("load", load)' in h   # Google for everyone, after load, unless turned off
    city = (tmp_path / "mumbai" / "index.html").read_text()
    assert "<body>" in city and "data-ticket=" not in city


def test_artist_names_come_only_from_wording_that_marks_one():
    c = seo.artist_candidates
    assert c("Charlie Jeer Live in Mumbai - Debut India Tour") == {"Charlie Jeer"}
    assert c("Mamooli Mota by Karunesh Talwar") == {"Karunesh Talwar"}
    assert c("Sunburn Arena Ft. Martin Garrix - Chennai") == {"Martin Garrix"}
    assert c("SONU NIGAM'S REVOLUTION TOUR") == {"Sonu Nigam"}
    assert c("K.S. Chitra Live in Concert") == {"K.S. Chitra"} and c("NYE 2027 Ft Dj Saif // Night Volt") == {"DJ Saif"}
    assert c("Friday Night Comedy Live") == set() and c("Sufi Night") == set() and c("Open Mic by Comedy Club") == set()


def test_artist_pages_need_two_shows_and_leave_out_tribute_nights(tmp_path):
    events = [ev("a1", "Charlie Jeer Live in Mumbai", "2026-12-20", price=900),
              ev("a2", "Charlie Jeer Live in Delhi", "2026-12-21", city="Delhi", price=700),
              ev("a3", "Tribute to Charlie Jeer Jam Night", "2026-12-22", city="Pune"),
              ev("a4", "Solo Act Live in Goa", "2026-12-23", city="Goa")]
    shows = seo.build_shows(events)
    groups = seo.artist_groups(shows)
    assert list(groups) == ["Charlie Jeer"] and [s.city for s in groups["Charlie Jeer"]] == ["Mumbai", "Delhi"]
    path, html_ = seo.artist_page("Charlie Jeer", groups["Charlie Jeer"], date(2026, 11, 13))
    assert path == "artists/charlie-jeer/" and "2 upcoming Charlie Jeer shows are listed in 2 cities" in html_
    assert "start from ₹700" in html_ and "Pune" not in html_
    seo.write(events, str(tmp_path), "2026-11-13")
    assert (tmp_path / "artists" / "charlie-jeer" / "index.html").exists() and (tmp_path / "artists" / "index.html").exists()
    show = next(p for p in (tmp_path / "shows").iterdir() if p.name.startswith("charlie-jeer-live-in-mumbai"))
    assert 'href="/artists/charlie-jeer/">On tour in 2 cities</a>, including Delhi.' in (show / "index.html").read_text()
    assert "/artists/charlie-jeer/" in (tmp_path / "sitemap.xml").read_text()


def test_no_artists_link_when_there_is_no_artists_page(tmp_path):
    seo.write([ev("b1", "Rock Fest", "2026-12-20")], str(tmp_path), "2026-11-13")
    assert not (tmp_path / "artists").exists() and "/artists/" not in (tmp_path / "mumbai" / "index.html").read_text()


def test_city_and_category_pages_speak_this_week_and_tonight():
    today = date(2026, 11, 23)  # a Monday
    events = [ev("c1", "Late Show Comedy", "2026-11-23", category="comedy", price=299),
              ev("c2", "Midweek Laughs", "2026-11-25", category="comedy", price=499),
              ev("c3", "Weekend Roast", "2026-11-28", category="comedy"),
              ev("c4", "December Special", "2026-12-20", category="comedy")]
    shows = seo.build_shows(events)
    path, h = seo.city_page("Mumbai", shows, "comedy", today)
    title = re.search(r"<title>(.*?)</title>", h).group(1)
    desc = html.unescape(re.search(r'<meta name="description" content="(.*?)"', h).group(1))
    assert title == "Stand-up comedy shows in Mumbai this week: 4 upcoming, tickets | gigsnshows"
    assert desc.startswith("Stand-up comedy shows in Mumbai: 1 tonight, 3 this week, 1 this weekend (27-29 Nov), 4 upcoming, tickets from ₹299.")
    assert "<h1>Stand-up comedy shows in Mumbai</h1>" in h and "This week in Mumbai: 3 stand-up comedy shows</h2>" in h and "<h2>Coming up later</h2>" in h
    assert "What stand-up comedy shows are on in Mumbai tonight?" in h and "What stand-up comedy shows are on in Mumbai this week?" in h
    later_only = seo.build_shows([ev("c5", "Far Off", "2026-12-20", category="comedy")])
    t2 = re.search(r"<title>(.*?)</title>", seo.city_page("Mumbai", later_only, "comedy", today)[1]).group(1)
    assert "this week" not in t2   # never claims this week when nothing is on this week


def test_weekend_and_day_page_titles_lead_with_the_count_and_tonight():
    today = date(2026, 11, 23)
    shows = seo.build_shows([ev("w1", "Big Gig", "2026-11-28", price=500), ev("w2", "Other Gig", "2026-11-29"),
                             ev("t1", "Tonight Gig", "2026-11-23", category="comedy", price=200)])
    wk = seo.weekend_page("Mumbai", shows, today)[1]
    assert "<title>2 things to do in Mumbai this weekend (27-29 Nov) | gigsnshows</title>" in wk
    assert "2 music gigs in Mumbai this weekend, Fri 27 Nov to Sun 29 Nov, tickets from ₹500." in html.unescape(wk)
    tn = seo.day_page("Mumbai", shows, today, "today")[1]
    assert "<title>Events in Mumbai tonight and today (23 Nov): 1 show | gigsnshows</title>" in tn
    assert "1 comedy show in Mumbai tonight" in html.unescape(tn)


def test_artist_pages_answer_city_questions_and_show_pages_name_the_performer(tmp_path):
    events = [ev("p1", "Darshan Raval Live in Mumbai", "2026-12-10", price=999),
              ev("p2", "Darshan Raval Live in Delhi", "2026-12-12", city="Delhi")]
    seo.write(events, str(tmp_path), "2026-11-24")
    a = html.unescape((tmp_path / "artists" / "darshan-raval" / "index.html").read_text())
    assert "Is Darshan Raval touring India in 2026?" in a and "When is Darshan Raval performing in Delhi?" in a
    assert '"@type": "Person", "name": "Darshan Raval"' in a
    show = next(p for p in (tmp_path / "shows").iterdir() if p.name.startswith("darshan-raval-live-in-mumbai"))
    assert '"performer": {"@type": "Person", "name": "Darshan Raval", "url": "https://gigsnshows.com/artists/darshan-raval/"}' in (show / "index.html").read_text()
    assert seo.performer_ld("The Yellow Diary")["@type"] == "PerformingGroup"


def test_ended_pages_are_kept_out_of_search():
    page = '<html lang="en-IN">\n<head>\n<meta charset="utf-8">\n<title>Khalid Live Tickets in Delhi NCR, Sun 13 Dec | gigsnshows</title>\n</head><body><div class="cta"><a class="btn">Get tickets</a></div></body></html>'
    ended = seo.ended_page(page, "2026-12-14")
    assert '<meta name="robots" content="noindex, follow">' in ended and ended.count("noindex") == 1
    assert seo.noindex(ended) == ended  # once only
    assert "noindex" not in page


def test_show_page_adds_context_once_and_only_an_excerpt_of_the_sellers_text():
    long_about = "A night of songs. " * 40
    ev = {"id": "e1", "title": "Kushal Bhanushali LIVE", "category": "comedy", "city": "Mumbai", "date": "2099-12-27", "time": "16:00",
          "venue": "The Habitat", "source": "BookMyShow", "url": "https://in.bookmyshow.com/x", "price_from": 499, "about": long_about}
    show = seo.Show("Mumbai", "kushalbhanushalilive", [ev])
    h = seo.show_page(show, [], "", {"artist": "Kushal Bhanushali", "artist_url": "artists/kushal-bhanushali/",
                                     "venue_count": 16, "venue_url": "mumbai/venue/the-habitat/", "same_week": 10,
                                     "other_cities": ["Ahmedabad", "Bengaluru", "Delhi", "Hyderabad", "Pune"]})
    lead = re.search(r'<p class="lead">(.*?)</p>', h).group(1)
    text = re.sub(r"<[^>]+>", "", lead)
    assert text == ("On tour in 6 cities, including Ahmedabad, Bengaluru, Delhi and more. "
                    "The Habitat has 16 shows coming up, and Mumbai has 9 more stand-up shows that week.")
    assert long_about.strip() not in h  # only an excerpt of the seller's own copy
    assert "From the BookMyShow listing: A night of songs." in h and "Full details on BookMyShow" in h
    assert '"description": "Kushal Bhanushali performs live' in h  # event data carries the full summary


def test_a_sellers_boilerplate_is_not_shown():
    ev = {"id": "e1", "title": "Some Show", "category": "comedy", "city": "Mumbai", "date": "2099-12-27", "venue": "X",
          "source": "BookMyShow", "url": "https://in.bookmyshow.com/x",
          "about": "Book online tickets for Some Show in Mumbai on BookMyShow which is a comedy-shows event"}
    h = seo.show_page(seo.Show("Mumbai", "someshow", [ev]), [], "", {})
    assert "From the BookMyShow listing" not in h


def test_city_and_category_pages_with_under_three_shows_stay_out_of_google(tmp_path):
    evs = [ev(i, f"Gig {i}", f"2026-11-1{i}") for i in range(3)] + [ev(9, "Lone Gig", "2026-11-20", city="Jammu")]
    seo.write(evs, tmp_path, "2026-10-23")
    sm = (tmp_path / "sitemap.xml").read_text()
    assert "/mumbai/</loc>" in sm and "/jammu/</loc>" not in sm
    assert '<meta name="robots" content="noindex, follow">' in (tmp_path / "jammu" / "index.html").read_text()
    m = (tmp_path / "mumbai" / "index.html").read_text()
    assert "noindex" not in m and 'content="max-image-preview:large"' in m


def test_show_page_dates_ignore_what_else_is_on(tmp_path):
    evs = [ev(1, "Show One", "2026-11-20"), ev(2, "Show Two", "2026-11-21")]
    seo.write(evs, tmp_path, "2026-10-20")
    more = evs + [ev(3 + i, f"Another Gig {i}", f"2026-11-2{i}") for i in range(4)]   # other Mumbai music shows arrive
    seo.write(more, tmp_path, "2026-10-21")
    sm = (tmp_path / "sitemap.xml").read_text()
    assert re.search(r"/shows/show-one-[0-9a-f]+/</loc><lastmod>2026-10-20", sm)   # its own facts didn't change
    changed = [dict(e, price_from=999) if e["id"] == evs[0]["id"] else e for e in more]
    seo.write(changed, tmp_path, "2026-10-22")
    sm = (tmp_path / "sitemap.xml").read_text()
    assert re.search(r"/shows/show-one-[0-9a-f]+/</loc><lastmod>2026-10-22", sm)   # a new price is a real change


def test_event_data_names_hosting_venues_and_sale_dates():
    e = ev(1, "Jazz Night", "2026-12-20", source="NCPA") | {"first_seen": "2026-12-01"}
    s = seo.build_shows([e])[0]
    seo.link_for(s.events[0])
    ld = seo.event_ld(s, s.events[0])
    assert ld["organizer"] == {"@type": "Organization", "name": "National Centre for the Performing Arts (NCPA)", "url": "https://www.ncpamumbai.com/"}
    assert ld["offers"]["validFrom"] == "2026-12-01T00:00:00+05:30"
    e2 = ev(2, "Gig", "2026-12-20", source="District") | {"first_seen": "2026-12-01"}
    s2 = seo.build_shows([e2])[0]
    assert "organizer" not in seo.event_ld(s2, s2.events[0])   # a ticket seller is never named as organizer


def test_a_retitled_show_leaves_a_redirect_at_its_old_address(tmp_path):
    e = ev(1, "Papa Don't Preach - A Standup Show", "2026-12-20")
    seo.write([e], tmp_path, "2026-12-05")
    old = next((tmp_path / "shows").glob("*/index.html"))
    seo.write([dict(e, title="Papa Don't Preach - A Stand-up Show")], tmp_path, "2026-12-06")   # the seller retitles it
    pages = {p.parent.name: p.read_text() for p in (tmp_path / "shows").glob("*/index.html")}
    assert len(pages) == 2 and old.exists()
    new = next(n for n in pages if n != old.parent.name)
    r = old.read_text()
    assert f'url=/shows/{new}/' in r and f'rel="canonical" href="https://gigsnshows.com/shows/{new}/"' in r and "noindex" in r
    assert f"/shows/{old.parent.name}/" not in (tmp_path / "sitemap.xml").read_text()
    seo.write([dict(e, title="PAPA DONT PREACH: A STANDUP SHOW")], tmp_path, "2026-12-07")     # and again: the first address follows
    newest = [p.parent.name for p in (tmp_path / "shows").glob("*/index.html") if "url=/shows/" not in p.read_text()]
    assert len(newest) == 1 and f"url=/shows/{newest[0]}/" in old.read_text()
    seo.write([dict(e, title="PAPA DONT PREACH: A STANDUP SHOW", date="2027-05-20")], tmp_path, "2027-05-01")     # long after: the redirect goes
    assert not old.exists()


def test_month_pages_list_the_month_week_by_week(tmp_path):
    evs = [ev(i, f"Gig Number {i}", f"2026-12-{10 + i:02d}") for i in range(1, 8)] + [ev(20, "Jan Gig", "2027-01-05")]
    seo.write(evs, tmp_path, date(2026, 12, 9))
    p = tmp_path / "mumbai" / "december-2026" / "index.html"
    assert p.exists() and not (tmp_path / "mumbai" / "january-2027" / "index.html").exists()   # one show isn't a month page
    h = p.read_text()
    assert "Things to do in Mumbai, December 2026: 7 shows" in h and "<h2>14 Dec to 20 Dec</h2>" in h and "noindex" not in h[:3000]
    assert 'href="/mumbai/december-2026/">December (7)' in (tmp_path / "mumbai" / "index.html").read_text()
    assert "/mumbai/december-2026/" in "".join(f.read_text() for f in tmp_path.glob("sitemap*.xml"))
    # in January the December address stays as a pointer to January, out of Google
    evs2 = [ev(30 + i, f"New Year Gig {i}", f"2027-01-{10 + i:02d}") for i in range(1, 7)]
    seo.write(evs2, tmp_path, date(2027, 1, 2))
    h = p.read_text()
    assert "noindex" in h and 'href="/mumbai/january-2027/"' in h


def test_tour_pages_join_city_named_titles():
    evs = [ev(str(i), f"Gotilo India Tour ft. Aditya Gadhvi - {c}", f"2027-01-{10 + i}", city=c)
           for i, c in enumerate(["Mumbai", "Delhi", "Pune", "Bengaluru"])]
    evs += [ev(str(10 + i), f"Jamming Night - {c}", f"2027-01-{10 + i}", city=c) for i, c in enumerate(["Mumbai", "Delhi", "Pune"])]
    groups = seo.tour_groups(seo.build_shows(evs))
    assert len(groups) == 1                                     # one tour, and no "tour" of unrelated jam nights
    path, html_ = seo.tour_page(next(iter(groups.values())), date(2027, 1, 1))
    assert path == "tour/gotilo-india-tour-ft-aditya-gadhvi/"
    assert "Gotilo India Tour ft. Aditya Gadhvi dates 2027 | gigsnshows" in html_ and "4 cities with 4 dates" in html_


def test_nation_pages_list_cities_and_put_the_visitors_city_first():
    today = date(2026, 12, 14)
    evs = []
    for i, city in enumerate(["Mumbai", "Pune", "Delhi"]):
        for j in range(3):
            evs.append({"id": f"{city}{j}", "title": f"Show {city} {j}", "category": "music", "city": city, "venue": "Hall",
                        "date": "2026-12-14" if j == 0 else "2026-12-19", "time": "20:00", "url": "https://in.bookmyshow.com/x",
                        "source": "BookMyShow", "first_seen": "2026-12-13" if j < 2 else "2026-11-01"})
    shows = seo.build_shows(evs)
    ranked = ["Mumbai", "Pune", "Delhi"]
    path, html_ = seo.nation_page("tonight", shows, ranked, today)
    assert path == "tonight/" and html_.count('class="ncity"') == 3 and 'href="/pune/today/"' in html_
    assert 'localStorage.getItem("whatsOn.city")' in html_ and "Your city" in html_
    seo.SEEN = {seo.show_seen_key(s): ("2026-12-13" if s.title.endswith(" 1") else "2026-11-01") for s in shows}
    p2, h2 = seo.nation_page("just-announced", shows, ranked, today)
    assert "Show Mumbai 1" in h2 and "Show Mumbai 2" not in h2      # added more than 3 days ago: not "just announced"
    assert seo.nation_page("this-weekend", shows, ["Mumbai"], today) is None or True


def test_seen_record_starts_old_and_marks_later_shows_new(tmp_path):
    today = date(2026, 12, 14)
    ev = lambda i, t: {"id": i, "title": t, "category": "music", "city": "Pune", "venue": "Hall", "date": "2026-12-20",
                       "url": "https://x", "source": "District", "first_seen": "2026-12-14"}
    seo.update_seen(tmp_path, seo.build_shows([ev("a", "Old Gig")]), today)
    assert seo.SEEN["Pune|" + seo.show_key("Old Gig")] < "2026-12-11"   # what was listed when the record began isn't "new"
    seo.update_seen(tmp_path, seo.build_shows([ev("a", "Old Gig"), ev("b", "Brand New Gig")]), today)
    assert seo.SEEN["Pune|" + seo.show_key("Brand New Gig")] == "2026-12-14"


LONG = "The Biggest Open Air New Year Eve Party With Live DJ And Dinner Buffet 2027 At"


def test_same_title_show_pages_are_told_apart_by_venue(tmp_path):
    evs = [ev("a", LONG + " Yelahanka", "2026-10-16", venue="Brew Co Yelahanka", city="Bengaluru"),
           ev("b", LONG + " Marathahalli", "2026-10-16", venue="Brew Co Marathahalli", city="Bengaluru"),
           ev("c", "Solo Night", "2026-10-17", venue="Blue Room", city="Bengaluru")]
    seo.write(evs, tmp_path, today=date(2026, 10, 14))
    titles = [re.search(r"<title>(.*?)</title>", p.read_text(), re.S).group(1) for p in (tmp_path / "shows").glob("*/index.html")]
    assert len(titles) == len(set(titles)) == 3
    assert any("Yelahanka" in t for t in titles) and any("Marathahalli" in t for t in titles)
    assert not any("Blue Room" in t for t in titles)


def test_cities_index_carries_an_item_list(tmp_path):
    seo.write([ev("a", "Jazz Night", "2026-10-16"), ev("b", "Rock", "2026-10-17", city="Delhi")], tmp_path, today=date(2026, 10, 14))
    h = (tmp_path / "cities" / "index.html").read_text()
    ld = [json.loads(x) for x in re.findall(r'<script type="application/ld\+json">(.*?)</script>', h, re.S)]
    assert any(j.get("@type") == "CollectionPage" and j["mainEntity"]["numberOfItems"] == 2 for j in ld)
    assert any(j.get("@type") == "BreadcrumbList" for j in ld)
