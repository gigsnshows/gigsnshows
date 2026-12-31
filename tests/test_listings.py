"""What counts as a show, and when two listings are the same show. Run: python -m pytest tests (from the repo root)."""
import os
import sys
from datetime import date

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from run import dedupe  # noqa: E402
from scrapers.base import NOT_SHOWS, event, tidy_title  # noqa: E402


@pytest.mark.parametrize("title", [
    "Kidz Play Park", "Tiny Twinkles Play Zone", "Wild Wonders Kids Play Area", "Play 'N' Learn \u2013 Inorbit Mall Malad",
    "Infinity Play Go-karting", "The Rising Gun Shooting Range", "Ziel Shooting Academy", "Private Open Sailing",
    "Xs 63 - Yacht Sailing in Mumbai", "MCA Museum & Stadium Tour", "Mumbai Midnight Cycling", "Jaipur Sunrise E-CYCLING TOUR",
    "Indoor Rock Climbing \u2013 High Rock, Powai", "AN EVENING WITH SHORT FILMS", "Pottery Workshop",
])
def test_activities_are_not_shows(title):
    assert NOT_SHOWS.search(title)


@pytest.mark.parametrize("title", [
    "A R Rahman \u2013 Wonderment Tour Live in Concert", "Aamne Saamne - Marathi Play", "Diljit Dosanjh - RuPay Aura India Tour, Mumbai",
    "Hamilton", "Archery Premier League", "Playboy: a comedy", "The Play That Goes Wrong", "SBI Green Marathon S7", "Papon Live In Concert",
    "Sunburn Festival", "Where Cocktails Meet Jazz at The Hedonist",
])
def test_real_shows_are_kept(title):
    assert not NOT_SHOWS.search(title)


def show(i, title, venue, source, date="2026-10-16", city="Goa"):
    return {"id": i, "title": title, "venue": venue, "source": source, "date": date, "city": city, "url": f"https://x/{i}", "image": None,
            "price_from": None, "lang": [], "time": ""}


def test_same_show_on_two_platforms_is_one_entry():
    out = dedupe([show("a", "Classic Rock ft. Medium rare", "Hard Rock Cafe | Chennai", "District", city="Chennai"),
                  show("b", "CLASSIC ROCK ft. Medium Rare", "Hard Rock Cafe Chennai", "Skillbox", city="Chennai")])
    assert len(out) == 1 and out[0]["sources"] == ["District", "Skillbox"] and set(out[0]["links"]) == {"District", "Skillbox"}


def test_different_nights_or_cities_stay_apart():
    out = dedupe([show("a", "Comedy Night", "A", "District"), show("b", "Comedy Night", "B", "Skillbox", date="2026-10-17"),
                  show("c", "Comedy Night", "C", "thumpN", city="Pune")])
    assert len(out) == 3


@pytest.mark.parametrize("raw, city, tidy", [
    ("A R Rahman | Wonderment Tour Live in Concert | Mumbai", "Mumbai", "A R Rahman \u2013 Wonderment Tour Live in Concert"),
    ("Mere Krishn | A Live Theatrical Experience | Delhi", "Delhi", "Mere Krishn \u2013 A Live Theatrical Experience"),
    ("*AN EVENING WITH POETRY*", "Mumbai", "AN EVENING WITH POETRY"),
    ("DJ Ganesh Live at UNVRS Vagator \u2013 ", "Goa", "DJ Ganesh Live at UNVRS Vagator"),
    ("Hamilton", "Mumbai", "Hamilton"),
    ("Arijit Singh India Tour - Pune", "Pune", "Arijit Singh India Tour - Pune"),
])
def test_titles_are_tidied(raw, city, tidy):
    assert tidy_title(raw, city) == tidy


def test_tidying_a_title_never_changes_the_id():
    """A show's id (and so anyone's saved copy of it) comes from the title as the site wrote it."""
    a = event("A R Rahman | Wonderment Tour Live in Concert | Mumbai", "2026-11-01", "District", "Mumbai", "music", "Jio World Garden")
    assert a["title"] == "A R Rahman \u2013 Wonderment Tour Live in Concert"
    from scrapers.base import make_id
    assert a["id"] == make_id("A R Rahman | Wonderment Tour Live in Concert | Mumbai", "2026-11-01", "Jio World Garden")


def test_a_title_with_no_clue_is_classed_from_the_description():
    from scrapers.parsers import _description_category
    assert _description_category("Samay Raina is back on the road. Catch Samay Raina Live for an evening of stand-up, stories and chaos.") == "comedy"
    assert _description_category("An evening of music with A.R. Rahman, as his compositions come alive in a spectacular live concert.") == "music"
    assert _description_category("Splash around all day in our water park. Sports, slides and a lazy river.") is None   # not a show
    assert _description_category("Create pottery with loved ones. Play with clay and take home your piece.") is None
    assert _description_category("") is None and _description_category(None) is None


def test_a_page_remembered_as_not_a_show_is_read_again_when_the_rules_change(tmp_path, monkeypatch):
    """Samay Raina Live was filed as 'not a show' under the first rules and stayed hidden, because remembered pages were never reread."""
    import json
    from scrapers import parsers
    mem = tmp_path / "district_pages.json"
    url = "https://www.district.in/events/samay-raina-live-mumbai-shanmukhananda-1-2027-buy-tickets"
    mem.write_text(json.dumps({url: {"m": "2026-10-12", "e": []}}))          # remembered under the older rules (no "v")
    monkeypatch.setattr(parsers, "DISTRICT_PAGES", mem)
    reads = []
    monkeypatch.setattr(parsers, "get_html", lambda u, *a, **k: reads.append(u) or None)
    sitemap = f"<urlset><url><loc>{url}</loc><lastmod>2026-10-12</lastmod></url></urlset>"
    parsers.parse_district_sitemap(sitemap, "x", {"name": "District"}, {"city": "Mumbai"})
    assert reads == [url]                                                  # read again
    mem.write_text(json.dumps({url: {"m": "2026-10-12", "e": [], "v": parsers.DISTRICT_RULES}}))
    reads.clear()
    parsers.parse_district_sitemap(sitemap, "x", {"name": "District"}, {"city": "Mumbai"})
    assert reads == []                                                     # up to date: left alone


@pytest.mark.parametrize("title,description,kind", [
    ("The Philosophy of Resonance – Satinder Sartaaj Live in Delhi", "Soulful Punjabi poetry, Sufi music and high-energy Bhangra in a live experience.", "music"),
    ("Vivek Samtani Live", "Get ready for a night of unadulterated laughter with sharp wit.", "comedy"),
    ("Asees Kaur Live at Rangtaari 2026", "An unforgettable celebration that brings music, culture and more.", "music"),
    ("Chennai's First-Ever Dhandiya Night in a Theme Park", "", "music"),
    ("Rang Raass 2026", "", "music"),
    ("Tribute to Fred Again | High Big Gigs", "", "music"),
    ("Jamming Night - Mumbai", "", "music"),
    ("Kidz Water Park", "Laughter, fun and music for the whole family all day.", None),  # no "live" in the title: not enough
    ("Pinnaca 2026", "", None),
])
def test_what_kind_of_show_from_title_and_description(title, description, kind):
    from scrapers.parsers import _show_kind
    assert _show_kind(title, description) == kind


@pytest.mark.parametrize("lat,lng,city", [
    (22.5638, 88.4649, "Kolkata"),   # Newtown
    (26.8131, 81.0201, "Lucknow"),   # Ekana Stadium
    (23.1499, 72.6847, "Ahmedabad"),  # Gift City, Gandhinagar
    (19.0330, 73.0297, "Mumbai"),    # Navi Mumbai
    (28.3765, 79.4653, None),        # Bareilly: no listed city near
])
def test_a_venue_with_no_known_city_name_is_placed_by_its_map_position(lat, lng, city):
    from scrapers.cities import nearest_city
    assert nearest_city(lat, lng) == city
    assert nearest_city(None, None) is None


@pytest.mark.parametrize("title", ["Raas Garba Flea Market & Brand Expo Vol - 8", "Diwali Flea Market"])
def test_markets_are_not_shows(title):
    assert NOT_SHOWS.search(title)


def test_small_towns_on_a_tour_are_cities():
    from scrapers.cities import detect_city
    assert detect_city("Satinder Sartaaj Live in Hisar") == "Hisar"
    assert detect_city("Divine - Banaras") == "Varanasi"
    assert detect_city("Parade Ground, Yamunanagar, Haryana") == "Yamuna Nagar"


def test_symphonic_is_music():
    from scrapers.base import guess_category
    assert guess_category("Red Bull Symphonic with Sunidhi Chauhan") == "music"


@pytest.mark.parametrize("title", [
    "India Retail Investors Expo & Conference 2026 – Chennai", "Moto Summit Kochi 2026", "Aim Montessori Dasara Mahotsava - Harikatha",
    "Skanda International School Chess Championship", "WINTER ARC 2026 VIRTUAL RUN & RIDE CHALLENGE", "Small World Run Club",
    "The Fun Boardgames Meetup", "Near-Venue Stay + Festival / Double", "Seed Business School Festival 2026 - Mumbai", "Slide School - Motoverse 2026",
])
def test_trade_school_and_club_events_are_not_shows(title):
    assert NOT_SHOWS.search(title)


@pytest.mark.parametrize("title", ["Hamilton", "Zakir Khan Live", "Sunburn Arena ft. DJ Snake", "Mumbai Half Marathon", "Comedy Club Night", "School of Rock"])
def test_these_stay_shows(title):
    assert not NOT_SHOWS.search(title)


def test_a_well_known_acts_page_needs_music_in_its_description_but_not_live_in_the_title():
    from scrapers.parsers import _show_kind
    assert _show_kind("25 Years Of The Raghu Dixit Project - Pune", "The music. Iconic songs and melodies.", loose=True) == "music"
    assert _show_kind("Timezone – Dhillon Plaza", "Level up your game, claw machines, in it for the laughs!", loose=True) is None
    assert _show_kind("Divine Banaras", "A Dev Diwali boat ride on the Ganga with fireworks.", loose=True) is None


@pytest.mark.parametrize("title,before,after", [
    ("A R Rahman – Wonderment Tour Live in Concert", "theatre", "music"),
    ("Saturday Night Live - Bryan Adams Tribute Ft. LiveWire Band", "theatre", "music"),
    ("‘Light of Bhakti: Bhajans Unplugged by Siyer’", "theatre", "music"),
    ("Halloween Night (Bolly vs Kolly) ft. DJ Deepika", "theatre", "music"),
    ("Hamlet", "theatre", "theatre"),
    ("Aamne Saamne - Marathi Play", "theatre", "theatre"),
    ("A Musical Play: Mamma Mia Concert Edition", "theatre", "theatre"),   # says play: leave it
    ("Samay Raina Live", "comedy", "comedy"),
])
def test_a_concert_filed_under_theatre_is_music(title, before, after):
    from scrapers.base import fix_category
    assert fix_category({"title": title, "category": before})["category"] == after


@pytest.mark.parametrize("title", ["Resin Trinket Tray Date", "Tie Dye Art", "Japanese Bowl Kintsugi", "Candle Wax Flower Tree", "Bad Drawing Party", "Playdate with Parents",
                                   "Play Date With Parents", "Rage Room Mumbai", "Rage Therapy", "Talking to the Moon", "Japanese Sumi e Art", "DIY Shell Mirror"])
def test_art_workshops_and_rage_rooms_are_not_shows(title):
    assert NOT_SHOWS.search(title)


@pytest.mark.parametrize("title", ["Resident Evil Live Orchestra", "Tie Me Up: a play", "The Moon and Sixpence", "Date Night Comedy"])
def test_lookalike_titles_stay(title):
    assert not NOT_SHOWS.search(title)


@pytest.mark.parametrize("title", ["Art Your Rock", "ZIMA - Zee Institute of Media Arts"])
def test_a_rock_painting_class_and_an_institute_are_not_shows(title):
    assert NOT_SHOWS.search(title)


def test_a_city_page_of_a_multi_city_tour_is_kept_even_though_it_names_the_tour_page_as_its_url(tmp_path, monkeypatch):
    """Aditya Rikhari's Mumbai page says its url is the general tour page, which a city list had already returned: the Mumbai show was dropped."""
    import json
    from datetime import date
    import scrapers.parsers as P
    page = "https://in.bookmyshow.com/events/tour-mumbai/ET00111111"
    mem = {page: {"t": date.today().isoformat(), "v": P.BMS_RULES,
                  "e": [{"id": "a1", "title": "Tour - Mumbai", "city": "Mumbai", "date": "2099-01-01", "url": "https://in.bookmyshow.com/events/tour/ET00999999"}]}}
    f = tmp_path / "bms.json"; f.write_text(json.dumps(mem)); monkeypatch.setattr(P, "BMS_PAGES", f)
    monkeypatch.setattr(P, "_returned", {"et00999999"})   # the general tour page was already on a city list
    html = f"<urlset><url><loc>{page}</loc></url></urlset>"
    out = P.parse_bms_sitemap(html, "x", {"name": "BookMyShow", "watch": []}, {})
    assert [e["city"] for e in out] == ["Mumbai"] and out[0]["url"] == page   # kept, and the Book button goes to the Mumbai page
    monkeypatch.setattr(P, "_returned", {"et00111111"})   # but a page that itself came up in a list is skipped
    assert P.parse_bms_sitemap(html, "x", {"name": "BookMyShow", "watch": []}, {}) == []


def test_one_page_with_a_different_date_in_each_city_is_not_a_tour_hub_copy():
    from run import drop_tour_hubs
    mk = lambda city, day, url, title: {"title": title, "city": city, "date": day, "url": url, "source": "BookMyShow"}
    page = "https://in.bookmyshow.com/events/baithak-live-by-akanksha-grover/ET001"
    other = "https://in.bookmyshow.com/events/baithak-live-by-akanksha-grover-talk/ET002"
    kept = drop_tour_hubs([mk("Mumbai", "2027-02-27", page, "Baithak live by Akanksha Grover"), mk("Kolkata", "2026-11-20", page, "Baithak live by Akanksha Grover"),
                           mk("Delhi", "2027-01-30", other, "Baithak live by Akanksha Grover - Talk")])
    assert len(kept) == 3
    # a real general page: the same first date copied under every city, with per-city pages of its own
    hub = "https://in.bookmyshow.com/events/aura-india-tour/ET010"
    evs = [mk("Mumbai", "2026-11-21", hub, "Aura India Tour"), mk("Delhi", "2026-11-21", hub, "Aura India Tour"),
           mk("Mumbai", "2026-11-27", "https://in.bookmyshow.com/events/aura-india-tour-mumbai/ET011", "Aura India Tour, Mumbai")]
    assert [e["url"] for e in drop_tour_hubs(evs)] == ["https://in.bookmyshow.com/events/aura-india-tour-mumbai/ET011"]


def test_detail_pages_looks_again_when_the_listing_comes_back_empty(monkeypatch):
    from scrapers import parsers
    page = '<a href="https://in.bookmyshow.com/plays/a-play/ET001">A play</a><a href="https://in.bookmyshow.com/plays/b-play/ET002">B</a>'
    calls = []
    def fake_get_html(url, use_render=False, wait_ms=2500, scroll=True, delay=0, lean=False):
        calls.append((url, wait_ms))
        if url.endswith("plays-hyderabad"):   # the listing: still empty on the first extra look, full on the second
            return page if len([c for c in calls if c[0].endswith("plays-hyderabad")]) >= 2 else "<html></html>"
        return ""                             # the event pages themselves: not needed here
    monkeypatch.setattr(parsers, "get_html", fake_get_html)
    monkeypatch.setattr(parsers, "_visited", set())
    src = {"name": "BookMyShow Plays", "render": True, "render_details": True, "link_pattern": "/plays/", "wait_ms": 1000}
    parsers.parse_detail_pages("<html></html>", "https://in.bookmyshow.com/explore/plays-hyderabad", src, {"city": "Hyderabad"})
    listing_calls = [c for c in calls if c[0].endswith("plays-hyderabad")]
    assert [c[1] for c in listing_calls] == [3000, 4000]                    # two more looks, waiting longer each time
    assert {c[0] for c in calls} >= {"https://in.bookmyshow.com/plays/a-play/ET001", "https://in.bookmyshow.com/plays/b-play/ET002"}  # and then it read the shows


def test_detail_pages_does_not_look_again_for_a_plain_page(monkeypatch):
    from scrapers import parsers
    calls = []
    monkeypatch.setattr(parsers, "get_html", lambda *a, **k: calls.append(a) or "")
    monkeypatch.setattr(parsers, "_visited", set())
    parsers.parse_detail_pages("<html></html>", "https://example.com/list", {"name": "X", "render": False}, {})
    assert calls == []


def test_jsonld_keeps_end_sale_start_and_real_organizer():
    from scrapers import base
    node = {"name": "Sufi Night", "startDate": "2026-11-07T14:30:00.000Z", "endDate": "2026-11-07T17:30:00.000Z",
            "location": {"name": "NCPA", "address": {"addressLocality": "Mumbai"}},
            "organizer": {"@type": "Organization", "name": "Associated Broadcasting Company Private Limited"},
            "offers": {"@type": "AggregateOffer", "lowPrice": 999, "offers": [{"@type": "Offer", "validFrom": "2026-09-20T04:30:00.000Z"}]}}
    e = base.jsonld_to_event(node, "District", "Mumbai", "music", "https://d/x")
    assert e["time"] == "20:00" and e["end"] == "2026-11-07T23:00"
    assert e["on_sale"] == "2026-09-20T10:00" and e["organizer"] == "Associated Broadcasting Company Private Limited"


def test_jsonld_ignores_ticket_sellers_and_unknown_times():
    from scrapers import base
    node = {"name": "Illustrated Talk", "startDate": "2026-11-07T05:30", "endDate": "2026-11-07T08:00",
            "location": {"name": "Hall", "address": {"addressLocality": "Mumbai"}}, "organizer": {"name": "BookMyShow"}}
    e = base.jsonld_to_event(node, "BookMyShow", "Mumbai", "talks", "https://b/x") or base.jsonld_to_event(node, "BookMyShow", "Mumbai", "music", "https://b/x")
    assert e and "organizer" not in e and "end" not in e and "on_sale" not in e


def test_organizer_url_only_when_stated_and_not_a_seller():
    from scrapers.base import organizer_url
    assert organizer_url({"name": "Acme", "url": "https://acme.example/about"}) == "https://acme.example/about"
    assert organizer_url({"name": "Acme", "url": "https://in.bookmyshow.com/x"}) == ""
    assert organizer_url({"name": "Acme"}) == "" and organizer_url("Acme") == "" and organizer_url(None) == ""


KCC_JS = '''window.KCC_HIDE_TITLES=["samay"];
window.KCC_CONFIG = { csv: "https://docs.google.com/spreadsheets/d/e/X/pub?gid=1&single=true&output=csv",
  tours: [ { "name": "T", "stops": [
      { "city": "Mumbai", "venue": "Khar Comedy Club, Khar West", "show": "Big Tour" },
      { "city": "Delhi", "venue": "The Piano Man Gurugram & Eldeco Centre", "show": "Big Tour · Delhi" } ] } ] };'''
KCC_CSV = ''',SHOW DETAILS,,,,,,,,,,
Ticket type,On website,Show name,Date,Time,Repeats,Venue,Category,Event type,Line-up,Language,Poster,KCC tickets,Ticket prices (auto),District link,BookMyShow link,Skip dates
Standard,Yes,Riff@KCC,,10:00 PM,"Every Mon, Tue, Wed",KCC,Comedy Riff,New material,,,riff-kcc.jpg,On,Regular:499:20,,,
Standard,Yes,Dreamgirl,28 Nov 2026,8:00 PM,,KCC,Solos,Stand-up,Karen Houge,English,https://drive.google.com/x,On,Early Bird:799:0 | Regular:999:10,,,
Standard,Yes,Urooj and the Broez,5 Dec 2026,"18:00:00 PM, 8:00 PM",,KCC,Experimental,Stand-up,"Shamik, Urooj",,,Off,,https://link.district.in/a,,
Standard,No,Old Show,29 Nov 2026,8:00 PM,,KCC,Solos,Stand-up,Someone,,,Off,,,,
Standard,Yes,Samay Secret Set,29 Nov 2026,8:00 PM,,KCC,KCC Exclusive,Stand-up,Samay Raina,,,On,,,,
Standard,Yes,Saturday Group Yoga,29 Nov 2026,9:30 AM,,Loft52,Loft52 Events,Wellness,Teacher,,,Off,,,,
Standard,Yes,While I Still Can,29 Nov 2026,7:00 PM,,Loft52,Loft52 Events,Mentalist ,Chaitanya Tamhane,Hinglish,,Off,,https://www.district.in/b,,
Standard,Yes,Big Tour · Delhi,30 Nov 2026,9:00 PM,,,KCC Exclusive,Stand-up,Big Comic,Hindi,,On,,,,
Standard,Yes,Past Show,1 Nov 2026,8:00 PM,,KCC,Solos,Stand-up,Someone,,,On,,,,
'''


def test_khar_comedy_club_sheet_keeps_only_what_its_site_shows():
    from scrapers.parsers import parse_kcc
    evs = parse_kcc(KCC_JS, "https://www.kharcomedyclub.com/config.js", {"name": "Khar Comedy Club"}, {"city": "Mumbai"},
                    today=date(2026, 11, 23), sheet=KCC_CSV)
    by = {}
    for e in evs:
        by.setdefault(e["title"], []).append(e)
    assert set(by) == {"Riff@KCC", "Dreamgirl ft. Karen Houge", "Urooj and the Broez ft. Shamik, Urooj", "While I Still Can ft. Chaitanya Tamhane", "Big Tour ft. Big Comic"}
    riff = by["Riff@KCC"]   # every Mon, Tue and Wed in the next two weeks
    assert [e["date"] for e in riff] == ["2026-11-23", "2026-11-24", "2026-11-25", "2026-11-30", "2026-12-01", "2026-12-02"]
    assert riff[0]["time"] == "22:00" and riff[0]["image"] == "https://www.kharcomedyclub.com/posters/riff-kcc.jpg"
    dg = by["Dreamgirl ft. Karen Houge"][0]
    assert dg["venue"] == "Khar Comedy Club" and dg["city"] == "Mumbai" and dg["price_from"] == 999 and dg["category"] == "comedy"
    assert dg["url"] == "https://www.kharcomedyclub.com/#/booking" and dg["image"] is None
    two = by["Urooj and the Broez ft. Shamik, Urooj"]
    assert sorted(e["time"] for e in two) == ["18:00", "20:00"] and len({e["id"] for e in two}) == 2
    assert two[0]["url"] == "https://link.district.in/a"
    assert by["While I Still Can ft. Chaitanya Tamhane"][0]["category"] == "theatre"
    tour = by["Big Tour ft. Big Comic"][0]
    assert tour["city"] == "Delhi" and tour["venue"] == "The Piano Man Gurugram"


def test_same_club_night_and_time_is_one_show():
    import run
    a = {"id": "a", "title": "Kullu being Kullu ft. Aaditya Kulshreshth: KCC", "date": "2026-11-23", "time": "20:00", "city": "Mumbai",
         "venue": "Khar Comedy Club", "source": "District", "url": "u1", "image": "i", "price_from": None}
    b = {"id": "b", "title": "Kullu being Kullu", "date": "2026-11-23", "time": "20:00", "city": "Mumbai",
         "venue": "Khar Comedy Club", "source": "Khar Comedy Club", "url": "u2", "image": None, "price_from": 474}
    c = {**b, "id": "c", "time": "22:00", "title": "Riff@KCC"}
    out = run.dedupe([a, b, c])
    assert len(out) == 2
    m = next(e for e in out if e["id"] == "a")
    assert m["sources"] == ["District", "Khar Comedy Club"] and m["price_from"] == 474 and m["links"]["Khar Comedy Club"] == "u2"


G5A_CAL = """<html><body>
<a href="https://warehouse.g5a.org/calendar/samna-by-jabbar-patel/?occurrence=2026-11-28">Samna by Jabbar Patel</a>
<a href="https://warehouse.g5a.org/calendar/samna-by-jabbar-patel/?occurrence=2026-11-28">View Detail</a>
<a href="https://warehouse.g5a.org/calendar/darakht-by-jyoti-dogra-premiere-in-residence/?occurrence=2026-11-12">Darakht (past)</a>
<a href="https://warehouse.g5a.org/calendar/a-theatre-adaptation-of-haroun-and-the-sea-of-stories-by-salman-rushdie/?occurrence=2026-12-02">Haroun</a>
<a href="https://warehouse.g5a.org/calendar/samna-by-jabbar-patel/">Get passes</a>
<a href="https://warehouse.g5a.org/?blackhole=0b114f49e8">G5A</a>
</body></html>"""

G5A_LD = """<script type="application/ld+json">{{"@context": "http://schema.org", "@type": "Event",
 "startDate": "{start}", "endDate": "{end}",
 "location": {{"@type": "Place", "name": "G5A Foundation for Contemporary Culture - Official", "image": "",
   "address": "G5A Foundation for Contemporary Culture - Official Mumbai  India 400 011"}},
 "organizer": {{"@type": "Person", "name": "", "url": ""}},
 "offers": {{"url": "{url}", "price": "0", "priceCurrency": "INR", "availability": "https://schema.org/InStock",
   "validFrom": "{day}T00:00"}},
 "performer": "", "description": "{about}", "image": "https://warehouse.g5a.org/wp-content/uploads/{slug}.jpg",
 "name": "{name}", "url": "{url}"}}</script>"""


def _g5a_page(name, slug, day, start, end, about, cats):
    url = f"https://warehouse.g5a.org/calendar/{slug}/?occurrence={day}"
    tags = "".join(f'<a rel="tag" href="https://warehouse.g5a.org/event-category/{c.lower()}/">{c}</a>' for c in cats)
    return url, "<html><head>" + G5A_LD.format(start=f"{day}T{start}:00+05:30", end=f"{day}T{end}:00+05:30", url=url,
                                                 day=day, about=about, slug=slug, name=name) + f"</head><body>{tags}</body></html>"


def test_g5a_lists_theatre_and_skips_films_and_past_dates():
    from scrapers.parsers import parse_g5a
    samna = _g5a_page("Samna by Jabbar Patel", "samna-by-jabbar-patel", "2026-11-28", "11:00", "13:30",
                      "G5A Cinema House presents a screening", ["Cinema", "Cinema House"])
    haroun = _g5a_page("A Theatre Adaptation of Haroun and the Sea of Stories by Salman Rushdie",
                       "a-theatre-adaptation-of-haroun-and-the-sea-of-stories-by-salman-rushdie", "2026-12-02", "18:00", "19:30",
                       "Grade 8 students perform a theatrical adaptation.", ["cityLAB", "Theatre"])
    pages = dict([samna, haroun])
    evs = parse_g5a(G5A_CAL, "https://warehouse.g5a.org/calendar/", {"name": "G5A Warehouse"}, {"city": "Mumbai"},
                    today=date(2026, 11, 26), pages=pages)
    assert [e["title"] for e in evs] == ["A Theatre Adaptation of Haroun and the Sea of Stories by Salman Rushdie"]
    e = evs[0]
    assert e["category"] == "theatre" and e["city"] == "Mumbai" and e["venue"] == "G5A Warehouse"
    assert e["date"] == "2026-12-02" and e["time"] == "18:00" and e["end"].startswith("2026-12-02T19:30")
    assert e["price_from"] is None  # the site's "0" is a blank, not a free show
    assert e["url"] == haroun[0] and e["image"].endswith(".jpg")


def test_g5a_skips_talks_even_under_theatre():
    from scrapers.parsers import parse_g5a
    url, page = _g5a_page("In Conversation with Jyoti Dogra", "in-conversation", "2026-12-05", "19:00", "20:00",
                          "A talk", ["Theatre"])
    cal = f'<a href="{url}">x</a>'
    assert parse_g5a(cal, "", {"name": "G5A Warehouse"}, {}, today=date(2026, 11, 26), pages={url: page}) == []


def test_proxy_settings_split_out_the_login():
    from scrapers.base import _proxy_settings
    assert _proxy_settings("http://user-in:p%40ss@gw.example.com:823") == {
        "server": "http://gw.example.com:823", "username": "user-in", "password": "p@ss"}
    assert _proxy_settings("http://gw.example.com:823") == {"server": "http://gw.example.com:823"}


def test_only_the_sites_own_page_goes_through_the_proxy():
    from scrapers.base import _proxy_allowed

    class Req:
        def __init__(self, url, kind):
            self.url, self.resource_type = url, kind
    keep = ["bookmyshow", "bmscdn"]
    assert _proxy_allowed(Req("https://in.bookmyshow.com/explore/music-shows-mumbai", "document"), keep, lean=True)
    assert not _proxy_allowed(Req("https://in.bmscdn.com/app.js", "script"), keep, lean=True)  # lean: page only
    assert _proxy_allowed(Req("https://in.bmscdn.com/app.js", "script"), keep)  # the full-page fallback runs its scripts
    assert not _proxy_allowed(Req("https://assets-in.bmscdn.com/poster.jpg", "image"), keep)
    assert not _proxy_allowed(Req("https://www.googletagmanager.com/gtm.js", "script"), keep)


def test_proxied_collector_on_trial_changes_nothing(monkeypatch, tmp_path):
    import run
    monkeypatch.setattr(run, "WHERE", "proxy")
    src = [{"name": "BookMyShow Sports", "proxy": "BMS_PROXY", "runs_on": ["mac"], "urls": []}]
    monkeypatch.setattr(run.yaml, "safe_load", lambda _: src)
    monkeypatch.delenv("BMS_PROXY", raising=False)
    wrote = []
    monkeypatch.setattr(run.health, "record", lambda *a, **k: wrote.append("health"))
    run.main()
    assert wrote == []  # a dry run: no health record, no events.json


def test_a_short_read_keeps_the_earlier_shows(monkeypatch):
    import run
    monkeypatch.setattr(run.health, "load", lambda: {"sources": {
        "BookMyShow": {"recent": [800, 820, 810, 790]}, "Tiny": {"recent": [6, 7, 5]}}})
    collected = [{"source": "BookMyShow"}] * 219 + [{"source": "Tiny"}] * 1
    assert run.short_reads(collected, ["BookMyShow", "Tiny"]) == {"BookMyShow": (219, 805.0)}
    collected = [{"source": "BookMyShow"}] * 700
    assert run.short_reads(collected, ["BookMyShow"]) == {}


def test_a_show_page_read_recently_is_reused_not_read_again(monkeypatch, tmp_path):
    from scrapers import parsers
    monkeypatch.setattr(parsers, "BMS_PAGES", tmp_path / "pages.json")
    monkeypatch.setattr(parsers, "_visited", set())
    page = """<html><head><script type="application/ld+json">{"@context":"https://schema.org","@type":"TheaterEvent","name":"Hamlet",
    "startDate":"2099-01-05T19:30","location":{"@type":"Place","name":"NCPA","address":{"addressLocality":"Mumbai"}},
    "url":"https://in.bookmyshow.com/plays/hamlet/ET00000001"}</script></head></html>"""
    reads = []
    monkeypatch.setattr(parsers, "get_html", lambda url, *a, **k: reads.append(url) or page)
    listing = '<a href="https://in.bookmyshow.com/plays/hamlet/ET00000001">Hamlet</a>'
    src = {"name": "BookMyShow Plays", "link_pattern": "/plays/", "detail_days": 3, "default_category": "theatre"}
    entry = {"city": "Mumbai", "category": None}
    first = parsers.parse_detail_pages(listing, "https://in.bookmyshow.com/explore/plays-mumbai", src, entry)
    parsers._visited.clear()
    again = parsers.parse_detail_pages(listing, "https://in.bookmyshow.com/explore/plays-mumbai", src, entry)
    assert len(reads) == 1 and [e["title"] for e in first] == [e["title"] for e in again] == ["Hamlet"]
    assert (tmp_path / "pages-details.json").exists()


def test_films_through_the_proxy_at_most_once_a_day(monkeypatch, tmp_path):
    import movies
    from datetime import datetime, timedelta, timezone
    monkeypatch.setattr(movies, "LAST_READ", tmp_path / "last.json")
    t = datetime(2026, 12, 2, 7, tzinfo=timezone.utc)
    assert movies._due("BookMyShow Movies", 20, t)
    assert not movies._due("BookMyShow Movies", 20, t + timedelta(hours=8))
    assert movies._due("BookMyShow Movies", 20, t + timedelta(hours=24))


def test_each_machine_keeps_a_short_report_of_what_it_read_from_bookmyshow(monkeypatch, tmp_path):
    import json
    import run
    monkeypatch.setattr(run, "REPORTS", tmp_path)
    monkeypatch.setattr(run, "WHERE", "proxy")
    for i in range(11):
        run.write_report({"BookMyShow Plays": {"total": 200 + i, "cities": {"Mumbai": 80}, "proxy_mb": 12.5}})
    r = json.loads((tmp_path / "proxy.json").read_text())
    assert r["machine"] == "proxy" and len(r["runs"]) == 9  # the last nine runs, newest first
    assert r["runs"][0]["sources"]["BookMyShow Plays"]["total"] == 210 and r["runs"][0]["proxy_mb"] == 12.5


def test_bookmyshow_index_that_fails_to_load_still_gives_the_remembered_shows(monkeypatch, tmp_path):
    import json
    from scrapers import parsers
    mem = tmp_path / "pages.json"
    url = "https://in.bookmyshow.com/events/arijit-singh-live/ET00000009"
    mem.write_text(json.dumps({url: {"t": "2099-01-01", "v": parsers.BMS_RULES,
                                     "e": [{"title": "Arijit Singh Live", "date": "2099-02-01", "city": "Pune"}]}}))
    monkeypatch.setattr(parsers, "BMS_PAGES", mem)
    out = parsers.parse_bms_sitemap("", "https://in.bookmyshow.com/sitemap/events-synopsis.xml", {"name": "BookMyShow"}, {})
    assert [e["title"] for e in out] == ["Arijit Singh Live"] and out[0]["url"] == url
    assert url in json.loads(mem.read_text())  # nothing forgotten


def test_city_files_hold_one_city_and_drop_cities_that_are_gone(tmp_path):
    import json as _json
    import run
    folder = tmp_path / "city"
    folder.mkdir()
    (folder / "old-town.json").write_text("{}")
    listing = {"updated_at": "2026-12-04T00:00:00Z", "cities": ["Mumbai", "New Delhi"], "genres": {}, "languages": [], "count": 3,
               "events": [{"id": "a", "city": "Mumbai"}, {"id": "b", "city": "New Delhi"}, {"id": "c", "city": "Mumbai"}]}
    assert run.write_city_files(listing, folder) == 2
    assert sorted(p.name for p in folder.iterdir()) == ["mumbai.json", "new-delhi.json"]
    m = _json.loads((folder / "mumbai.json").read_text())
    assert m["partial"] is True and m["city"] == "Mumbai" and [e["id"] for e in m["events"]] == ["a", "c"]
    assert m["cities"] == ["Mumbai", "New Delhi"] and m["city_counts"] == {"Mumbai": 2, "New Delhi": 1} and m["count"] == 2


def test_g5a_reads_the_blurb_when_the_category_does_not_say():
    from scrapers.parsers import parse_g5a
    jazz = _g5a_page("Rowthiram Pazhagu Premiere by Tamil Jazz Collective - In Residence", "rowthiram", "2026-12-11", "19:00", "20:30",
                     "Harini Iyer, founder and bandleader of Tamil Jazz Collective, wrote a song", ["in residence"])
    dance = _g5a_page("Parabola of Dance 2026", "parabola", "2026-12-23", "19:00", "21:00",
                      "An evening bringing together three dancers and choreographers", [])
    poets = _g5a_page("I THOUGHT THIS WAS JOY: A double act", "joy", "2026-12-08", "19:00", "20:30",
                      "Two poets launch their books and engage in conversation on poetry", ["Language Arts"])
    pages = dict([jazz, dance, poets])
    cal = "".join(f'<a href="{u}">x</a>' for u in pages)
    evs = parse_g5a(cal, "", {"name": "G5A Warehouse"}, {}, today=date(2026, 12, 6), pages=pages)
    assert sorted((e["title"], e["category"]) for e in evs) == [
        ("Parabola of Dance 2026", "theatre"), ("Rowthiram Pazhagu Premiere by Tamil Jazz Collective - In Residence", "music")]


def test_trending_adds_up_signals_from_the_counter():
    import run
    a = {"id": "1", "title": "Samay Raina Live | Mumbai", "city": "Mumbai"}
    b = {"id": "2", "title": "Kenny Sebastian", "city": "Mumbai"}
    sa, sb = run.show_sig(a), run.show_sig(b)
    assert sa == "46eebec8"                                  # the same hash the page computes (fnv8 of "samayrainalive|Mumbai")
    film = {"title": "Dhurandhar", "city": "Mumbai"}
    report = {"2026-12-07": {"ticket": {f"t-{sa}": 2, f"o-{sb}": 3, f"p-{min(sa, sb)}-{max(sa, sb)}": 2,
                                        f"m-{run.film_sig(film)}": 1, "bookmyshow": 9, "t-deadbeef": 5}},
              "2026-12-04": {"ticket": {f"t-{sb}": 4}}}
    t = run.trending(report, [a, b], [film], "2026-12-07")
    assert t["shows"] == {sa: 6.0, sb: 9.0}                   # 2 bookings x3; 3 opens x1 + 4 bookings x3 halved after 3 days
    assert t["movies"] == {run.film_sig(film): 3.0}
    assert t["pairs"] == {sa: {sb: 2.0}, sb: {sa: 2.0}}       # unknown shows and seller totals are left out


def test_a_show_page_that_shows_its_date_only_once_loaded_is_read_from_its_labelled_fields():
    from scrapers.base import labelled_event
    html = ("<html><head><meta property='og:title' content='Agam Live In Mumbai | Performing Arts | Nita Mukesh Ambani Cultural Centre'>"
            "</head><body><h1>'Agam Live in Mumbai'</h1><div>MUSIC</div><span>Venue</span><span>The Grand Theatre</span>"
            "<span>Date</span><span>March 20, 2027</span><span>Showtime</span><span>19:30</span><p>Carnatic progressive rock.</p></body></html>")
    e = labelled_event(html, "NMACC", "Mumbai", None, "https://www.nmacc.com/performing-arts/agam-live-in-mumbai/")
    assert (e["title"], e["date"], e["time"], e["venue"], e["category"]) == ("Agam Live in Mumbai", "2027-03-20", "19:30", "The Grand Theatre", "music")
    assert labelled_event(html.replace("March 20, 2027", "Coming soon"), "NMACC", "Mumbai", None, "u") is None   # no date shown: no show


def test_concerts_and_dance_described_without_the_usual_words_are_kept():
    from scrapers.base import guess_category
    assert guess_category("Aditya Gadhvi Live. One of India's most celebrated folk voices brings the sounds of Gujarat") == "music"
    assert guess_category("Playback singer Sayli Kamble celebrates the voices of women") == "music"
    assert guess_category("Two dance interpretations: a Kathak choreography and a Bharatanatyam piece") == "theatre"
    assert guess_category("Bollywood dance night with DJ Rohit") == "music"     # plain "dance" stays a club night


def test_render_fallback_reuses_pages_it_has_read_so_new_ones_get_the_slots(tmp_path, monkeypatch):
    from scrapers import parsers
    monkeypatch.setattr(parsers, "BMS_PAGES", tmp_path / "bms_pages.json")
    links = [f"https://www.nmacc.com/performing-arts/show-{i}/" for i in range(3)]
    page = lambda n: (f"<html><head><meta property='og:title' content='Show {n} concert'></head><body><h1>Show {n} concert</h1>"
                      "<span>Date</span><span>March 20, 2030</span></body></html>")
    loads = []
    monkeypatch.setattr(parsers, "collect_links", lambda html, url, pat: links)
    def fake_get(url, render=False, *a, **k):
        if render:
            loads.append(url)
            return page(url.rstrip("/")[-1])
        return "<html><body>Loading...</body></html>"
    monkeypatch.setattr(parsers, "get_html", fake_get)
    src = {"name": "NMACC", "link_pattern": "/performing-arts/", "render_fallback": 2}
    parsers._visited.clear()
    first = parsers.parse_detail_pages("", "https://www.nmacc.com/calendar/", src, {"city": "Mumbai"})
    assert len(first) == 2 and len(loads) == 2          # the limit: two fully loaded pages a run
    parsers._visited.clear(); loads.clear()
    second = parsers.parse_detail_pages("", "https://www.nmacc.com/calendar/", src, {"city": "Mumbai"})
    assert loads == [links[2]] and len(second) == 3      # the two already read are reused; the third gets a slot


def test_live_in_title_is_music_not_theatre():
    from scrapers.base import fix_category
    assert fix_category({"category": "theatre", "title": "Agam Live In Mumbai"})["category"] == "music"
    assert fix_category({"category": "theatre", "title": "Hamlet Live in Concert Theatre Play"})["category"] == "theatre"


def test_prithvi_reads_the_rebuilt_feed_with_dates_but_no_times():
    import json
    from scrapers import parsers
    def show(code, title, genre):
        return {"EventCode": code, "EventTitle": title, "Genre": genre, "strLanguage": "Hindi", "ImageCode": code,
                "Event_strUrlMapping": f"https://in.bookmyshow.com/plays/x/{code}"}
    feed = {"BookMyShow": {"aEV": [show("a", "A Play", "Drama,Theatre"), show("b", "A Recital", "Western Classical,Concerts"), show("c", "A Screening", "Drama,Films")],
                           "aSI": [{"EventCode": c, "ShowDateCode": "20990102"} for c in "abc"]}}
    out = parsers.parse_prithvi(json.dumps(feed), "https://x", {"name": "Prithvi Theatre"}, {"city": "Mumbai"})
    assert [(e["title"], e["category"], e["date"], e["time"]) for e in out] == [("A Play", "theatre", "2099-01-02", ""), ("A Recital", "music", "2099-01-02", "")]
    assert out[0]["url"] == "https://in.bookmyshow.com/plays/x/a" and out[0]["price_from"] is None
