import json
from pathlib import Path

import movies

FIX = Path(__file__).parent / "fixtures" / "district_movies_mumbai.json"


def district_page():
    f = json.loads(FIX.read_text())
    data = {"props": {"pageProps": {"data": {"serverState": {"EDSResponse": {"rails": f["rails"]}}}}}}
    links = "".join(f'<a href="{u}">x</a>' for u in f["links"])
    return f'<html><body>{links}<script id="__NEXT_DATA__" type="application/json">{json.dumps(data)}</script></body></html>'


BMS_PAGE = """<html><body>
<a href="https://in.bookmyshow.com/movies/mumbai/ramayana-3dhindi/ET00493076"><div><div data-content="Ramayana (3D Hindi)"><div><img src="https://assets-in.bmscdn.com/discovery-catalog/events/tr:w-400,h-600,bg-CCCCCC,l-end/et00493076-abcdefg-portrait.jpg" alt="Ramayana (3D Hindi)"></div></div><div><div><div>Ramayana (3D Hindi)</div></div><div><div>U</div></div><div><div>Hindi</div></div><h3>Ramayana</h3></div></div></a>
<a href="https://in.bookmyshow.com/movies/mumbai/avengers-doomsday/ET00439706"><div><div><div><img src="https://assets-in.bmscdn.com/x/et00439706-qwerty-portrait.jpg" alt="Avengers: Doomsday"></div></div><div><div><div>Avengers: Doomsday</div></div><div><div>UA16+</div></div><div><div>English, Hindi, Tamil, Telugu</div></div></div></div></a>
<a href="https://in.bookmyshow.com/movies/mumbai/avengers-doomsday/ET00439706"><div>dup</div></a>
</body></html>"""


def test_district_city_page_gives_each_film_once_with_its_details():
    films = movies.parse_district(district_page(), "mumbai")
    assert [f["title"] for f in films] == ["Ramayana", "Yeh Prem Mol Liya", "Gunmaaster G9", "Eetha"]  # the full rail first
    r = films[0]
    assert r["url"] == "https://www.district.in/movies/ramayana-movie-tickets-in-mumbai-MV176276"
    assert r["cert"] == "U" and r["lang"] == ["Hindi"] and r["formats"] == ["3D"]
    assert r["genres"] == ["Epic", "Mythological"] and r["runtime"] == 195 and r["release"] == "2026-11-05"
    assert films[3]["release"] == "2026-12-04" and films[3]["trailer"] == "nCa4BGy3MJ8"


def test_bookmyshow_cards():
    films = movies.parse_bms(BMS_PAGE, "mumbai")
    assert [f["title"] for f in films] == ["Ramayana", "Avengers: Doomsday"]
    assert films[0]["key"] == "ramayana" and films[0]["cert"] == "U" and films[0]["lang"] == ["Hindi"]
    assert films[0]["image"] == "https://assets-in.bmscdn.com/discovery-catalog/events/tr:w-400,h-600/et00493076-abcdefg-portrait.jpg"
    assert films[1]["lang"] == ["English", "Hindi", "Tamil", "Telugu"]


def test_a_film_on_both_platforms_is_listed_once_with_both_links():
    reads = {"District": {"Mumbai": movies.parse_district(district_page(), "mumbai")},
             "BookMyShow": {"Mumbai": movies.parse_bms(BMS_PAGE, "mumbai")}}
    out, _ = movies.apply({"movies": []}, reads, today="2026-12-02")
    titles = [m["title"] for m in out["movies"]]
    assert titles.count("Ramayana") == 1 and "Avengers: Doomsday" in titles and len(titles) == 5
    ram = next(m for m in out["movies"] if m["title"] == "Ramayana")
    assert ram["sources"] == ["District", "BookMyShow"] and set(ram["links"]) == {"District", "BookMyShow"}
    assert ram["genres"] == ["Epic", "Mythological"]  # District's details kept


def test_a_film_a_platform_drops_loses_that_link_and_goes_when_none_list_it():
    films = movies.parse_district(district_page(), "mumbai")
    out, _ = movies.apply({"movies": []}, {"District": {"Mumbai": films}})
    out, _ = movies.apply(out, {"District": {"Mumbai": films[:3]}})  # Eetha gone
    assert "Eetha" not in [m["title"] for m in out["movies"]]


def test_a_short_read_only_adds():
    many = [{"key": f"film{i}", "title": f"Film {i}", "url": f"u{i}"} for i in range(10)]
    out, _ = movies.apply({"movies": []}, {"District": {"Mumbai": many}})
    out, report = movies.apply(out, {"District": {"Mumbai": many[:2]}})
    assert len(out["movies"]) == 10 and report[("District", "Mumbai")][2] is True


def test_movie_pages_for_google():
    from scrapers import seo
    reads = {"District": {"Mumbai": movies.parse_district(district_page(), "mumbai"),
                          "Pune": movies.parse_district(district_page(), "pune")[:1]},
             "BookMyShow": {"Mumbai": movies.parse_bms(BMS_PAGE, "mumbai")}}
    out, _ = movies.apply({"movies": []}, reads, today="2026-12-02")
    pages = seo.seo_movies.write_pages(out["movies"], "2026-12-02", {
        "page": seo.page, "esc": seo.esc, "slug": seo.slug, "clip": seo.clip, "img_tag": seo.img_tag, "thumb": seo.thumb,
        "faq_html": seo.faq_html, "faq_ld": seo.faq_ld, "breadcrumb_ld": seo.breadcrumb_ld, "SITE": seo.SITE})
    assert {"movies/index.html", "movies/mumbai/index.html", "movies/pune/index.html",
            "movies/mumbai/ramayana/index.html", "movies/mumbai/eetha/index.html"} <= set(pages)
    ram = pages["movies/mumbai/ramayana/index.html"]
    assert "<title>Ramayana (Hindi) movie tickets in Mumbai | gigsnshows</title>" in ram
    assert '"@type": "Movie"' in ram and '"duration": "PT3H15M"' in ram and '"contentRating": "U"' in ram
    assert "Book on District" in ram and "Book on BookMyShow" in ram
    assert 'href="/movies/pune/ramayana/"' in ram  # also showing in Pune
    assert "Releasing Fri 4 Dec 2026" in pages["movies/mumbai/eetha/index.html"]
    assert "Coming soon" in pages["movies/mumbai/index.html"]


def test_a_film_with_a_subtitle_on_one_platform_is_still_one_film():
    d = [{"key": "bala369atajanikaanche", "title": "Bala 369: Atajani Kaanche", "lang": ["Telugu"], "url": "d"},
         {"key": "ramayanathelegendofprincerama", "title": "Ramayana: The Legend of Prince Rama", "lang": ["English"], "url": "d2"}]
    b = [{"key": "bala369", "title": "Bala 369", "lang": ["Telugu"], "url": "b"},
         {"key": "ramayana", "title": "Ramayana", "lang": ["Hindi"], "url": "b2"}]
    out, _ = movies.apply({"movies": []}, {"District": {"Bengaluru": d}})
    out, _ = movies.apply(out, {"BookMyShow": {"Bengaluru": b}})
    titles = sorted(m["title"] for m in out["movies"])
    assert titles == ["Bala 369: Atajani Kaanche", "Ramayana", "Ramayana: The Legend of Prince Rama"]  # a different language is a different film
    bala = next(m for m in out["movies"] if m["title"].startswith("Bala"))
    assert set(bala["links"]) == {"District", "BookMyShow"}


def test_an_earlier_separate_listing_is_folded_in():
    d = [{"key": "bala369atajanikaanche", "title": "Bala 369: Atajani Kaanche", "lang": ["Telugu"], "url": "d"}]
    b = [{"key": "bala369", "title": "Bala 369", "lang": ["Telugu"], "url": "b"}]
    two = {"movies": [dict(id="x", city="Pune", key="bala369atajanikaanche", title="Bala 369: Atajani Kaanche", lang=["Telugu"],
                           sources=["District"], links={"District": "d"}, rank={"District": 0}),
                      dict(id="y", city="Pune", key="bala369", title="Bala 369", lang=["Telugu"],
                           sources=["BookMyShow"], links={"BookMyShow": "b"}, rank={"BookMyShow": 0})]}
    out, _ = movies.apply(two, {"BookMyShow": {"Pune": b}})
    assert [m["title"] for m in out["movies"]] == ["Bala 369: Atajani Kaanche"] and set(out["movies"][0]["links"]) == {"District", "BookMyShow"}
