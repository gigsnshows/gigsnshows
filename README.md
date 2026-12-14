# gigsnshows

One page for live music, theatre, sports and stand-up across India's cities, collated from District, BookMyShow, NCPA, NMACC, Prithvi Theatre, The Piano Man, thumpN and Skillbox.

- `index.html` – the dashboard (static, works on mobile and desktop)
- `data/events.json` – the listings the page reads
- `sources.yaml` – **where listings come from; edit this to add sites**
- `run.py` + `scrapers/` – reads every source and writes the JSON
- `.github/workflows/update.yml` – runs the collector twice a day and publishes

First-time visitors get a two-step **onboarding**: their city, then what they're into (categories, genres, and which languages they want shows in). It's saved in their browser; "Edit" on the For you row, or "Your interests" in the footer, reopens it.

**For you** also learns from behaviour, kept in the browser only (`whatsOn.profile` in localStorage): shows opened in the swipe view for a couple of seconds, saved to Wanna Go, shared, or clicked through to buy, plus genre chips tapped and searches — each adding weight to that show's genres, category and venue (and search words). Older activity fades with a 30-day half-life. Genres you picked count for much more than a whole category you picked, and "happening soon" is only a small nudge, so a rock fan isn't shown every play on tonight. **Not for me** (thumbs-down in the swipe view) hides that show from For you and pushes down its genres, venue and language. Picked languages leave shows in other languages out of For you; shows that don't say which language stay in. The row says why ("Because you like Jazz & blues · NCPA"), and onboarding has a "Forget what I've browsed" button.

**Languages** are read by the collector (`language()` in `scrapers/genres.py`): a language named in the title, then in the description (ignoring "with English subtitles"), then — for plays — Mumbai and Pune's Marathi natyagruhas. Each show carries them as `lang`, and theatre and stand-up also get a language genre chip (Marathi, Hindi…) that never crowds out the other genres.

**Tapping any card opens the swipe view** — one show per screen (poster, genres, date, venue, description, other dates, a large When and Where panel with the venue opening in Maps, Tickets / Save to My shows / Share / Not for me) — and swiping up moves through the rest of that row, TikTok-style. "Swipe" on the For you row starts a personal feed. Back closes it. Cmd/Ctrl-click a card still goes straight to the ticket site.

**Dates:** a chip row on Home, the category tabs and search — Any time, Tonight, Tomorrow, This weekend (Fri–Sun), Next 7 days, or Pick a date (the device's own calendar). It filters everything except Wanna Go and is kept in the link (`?when=weekend`, `?when=2026-10-03`).

**Repeat shows are one card:** a show on several dates (or at several venues) appears once, at its earliest date, with a "4 dates" / "2 venues" / "2 times" badge; the swipe view lists the other dates.

**Book by voice** (the round mic button, bottom right): only for finding and booking live shows. Say or type a request, or tap one of the examples it opens with:
- a show, artist or venue ("Papon", "who's playing at NCPA tomorrow"), a kind of show or genre ("stand-up", "jazz", "a Marathi play"), a day ("tonight", "next Friday", "12th October", "aaj", "kal"), a city, a budget ("under ₹500", "cheap") and a number of tickets;
- or just ask for ideas ("what's on this weekend", "recommend something for Saturday", "surprise me"), answered with that person's For you picks.

It lists up to five shows with posters; each **Book** button opens that show's ticket page, where seats are picked and paid for. If nothing fits that day it offers the next dates in the same city, then other cities; if a word matches nothing ("comedy in Bandra") it says so and offers what does fit. When the request was spoken, a one-line summary is read aloud.

It turns everything else away with the same short reply and examples: requests naming nothing show-related ("hello", "call mom"), off-topic ones (weather, news, jokes, food, cabs, flights, money, alarms, translation, "ignore your instructions…") unless they also name a listed show or venue outright ("how much are tickets for Papon"), and films ("gigsnshows lists live shows, not films"). The word lists are at the top of the "book by voice" section of `index.html`'s script. Speech-to-text is the browser's own (Chrome, Edge, Safari; elsewhere it's type-only), and nothing spoken is stored or sent to analytics; `voice_request` records only the outcome (found, found_other_day, found_elsewhere, none, out_of_scope, film).

**Who's in? (plans with friends).** In the swipe view, "Who's in? Plan with friends" turns a show into a plan: the person who starts it shares a link (it previews with the show's poster like any shared show), and anyone who opens it types a first name and taps Going / Maybe / Can't. Everyone sees the answers live. Saying Going also puts the show on your Wanna Go list. No login needed: Firebase signs friends in anonymously so each answer has an owner. Starting a plan on a show you already planned reopens the same plan. **Plan a night out** (the chip at the end of the date row on Home): pick a night and up to five shows from what's on in the city, and friends vote **I'd go** / **Maybe** on each (or say they can't make it); every show shows who'd go and the one ahead gets a "Most votes" badge, with **Tickets** and **Plan just this one** on each. A night is a plan document with `eventIds` (2–5 shows) and each answer carries `votes` (show id → yes/maybe); a person's overall answer follows from their votes (any yes = going), and saying yes to a show also puts it on their Wanna Go list. Night plans share a generic link (a night has no single poster) with the show names in the message. Home has a **Your plans** row (after Wanna Go) listing the plans you started or answered whose show is still on, each card showing who's coming ("3 going · 1 maybe"); tapping one opens the plan. Plan ids are kept in the browser and, if you log in, in your account, so the row follows you across devices; a plan its creator deleted drops out of the row. Answers can be changed or removed, and the creator can delete the plan.

Behind it: `plans/<12-letter id>` in Firestore (show details, creator) with `plans/<id>/replies/<uid>` (name, answer). Setup, beyond the login's: in the Firebase console, **Authentication → Sign-in method → Anonymous → Enable**, and publish `firestore.rules` (the one source of truth for every collection: `users`, `plans`, `lists`) under Firestore → Rules.

Analytics events: `plan_create`, `plan_open` (from: new / own / link; owner), `plan_reply` (answer; role owner or friend; night), `night_builder_open`, `plan_create` also carries `night` and `shows`, `shared_link_open` with status `plan`, and `ticket_click` with `via: plan`. Share pages (`/s/<id>`) pass a `?plan=` query through to the dashboard.

**Shared My shows lists.** In the My shows row, "＋ Share my shows with friends" makes a group page and a link (`/?list=<id>`). Friends who open it can see the group's picks and **Join**, which shares their first name and their own Wanna Go with the group; the page then ranks shows by how many of the group want to go, with a "Shows several of us want" filter for the overlap. Each show has **Tickets**, **Plan it** (starts a "Who's in?" plan) and **+ Wanna go**. A joined list stays in step with your Wanna Go list; you can leave it, and its creator can delete it. Lists you've made or opened show as chips in the Wanna Go row and follow you across devices if you log in. Logging in from a guest session now upgrades that session in place (`linkWithPhoneNumber`), so your plans and lists stay yours; if the number already has an account you're signed in to it instead.

Firestore: `lists/<12-letter id>` (name, creator) and `lists/<id>/members/<uid>` (first name, Wanna Go ids); rules are in `firestore.rules`.

Analytics events: `list_create`, `list_open` (from: new / chip / link; owner), `list_join`, `shared_link_open` with status `list`, `ticket_click` with `via: list`.

**Search** (magnifier in the top bar, or `/`) matches every word against title, venue, city, category, genres and description, in the current city or all cities, with category and genre chips to narrow the results.

The **Home** tab is a browse-everything view — **For you** (interests and behaviour first, then shows listed by several platforms and happening soon; one card per show), **My shows** (formerly Wanna Go; tap the heart under any card; saved in your browser), Tonight, This Weekend, Just Announced (shows first seen in the last few days), **From Your Favourite Venues** (edit the `FAVOURITE_VENUES` list at the top of the `<script>` in `index.html` to change which venues get a row), then one row per category.

Each category tab has **genre chips** (Jazz & blues, Stand-up, Running, Marathi…) for the genres showing in that city. Genres are tagged by the collector from each show's title and description — the list and keywords are in `scrapers/genres.py`. Workshops and classes (pottery, painting dates…) are left out; see `NOT_SHOWS` in `scrapers/base.py`.

**Ask gigsnshows (chat).** The mic button opens a chat: say or type what you're in the mood for ("something funny this weekend under 800"; English, Hindi or Hinglish) and an AI answers in a sentence or two with the matching shows as cards. It runs on the wallet server (`api.gigsnshows.com`, code in `wallet-server/chat.py`, outside this repo): Claude Haiku searches the listings through one tool, and every show it names is checked against `events.json` before anything reaches the page, so it can't invent one. It never books; each card's button opens the ticket seller. Limits: 20 messages per device per day (a random id in localStorage `gns-cid`), 150 per network, 500 in total (env `CHAT_PER_PERSON`, `CHAT_PER_IP`, `CHAT_DAILY_CAP`); past a limit, or if the server is down, the old rule-based finder (`answerRequest` in `index.html`) answers instead. No message text is stored, only the counts. Analytics: `chat_message` (method, result).

**Contact auto-reply.** Messages from the contact form are answered by a Google Apps Script in the hello@gigsnshows.com Workspace account (`tools/autoreply/Code.gs`, pasted into script.google.com; this copy is the reference). Every minute it reads new Web3Forms emails, looks up the show's own page and the sender's city file on the site, has Claude write the answer from those facts only, checks that every link in it came from those facts, and sends it from hello@ signed by Mahesh with three questions (city, how they found us, features wanted). Privacy/data and venue-listing messages, Claude's own "review" calls, unknown links, more than 3 replies to one address a day or 60 in total become Gmail drafts labelled `gigsnshows/needs-you`, with a note to `COPY_TO`. Settings are Script properties: `ANTHROPIC_API_KEY`, `COPY_TO`, `MODEL`, `DRY_RUN`.

**Ticket wallet.** It lives only in the profile: after logging in with a mobile number, the account icon's card has "Ticket wallet"; there is no wallet row on the home page and no link in the footer, and "Connect Gmail" appears only inside the wallet. (`?videodemo` still drives the launch video.) "See how it works" opens a sample wallet from real listings (no login, no server; the QR is a harmless sample). "Connect Gmail" needs a phone login, then sends the person to Google (read-only `gmail.readonly`); the wallet server finds booking emails from ticket sellers, an AI reads them, and the event, date, venue, booking ID, seats and QR are kept encrypted. It's labelled **limited to invited testers** because Google's verification of the app is pending: until then only the test users listed in Google Cloud > Google Auth Platform > Audience can connect. Disconnect, remove a ticket and Delete everything are in the wallet sheet, and deleting the account clears the wallet first. Analytics: `wallet_open`, `wallet_sample`, `wallet_connect_start`, `wallet_remove|disconnect|wipe`.

**Light and dark.** The site follows the device's light or dark setting, and flips with it, until the person uses the sun/moon button in the header (a "Light mode" / "Dark mode" link in the footer on phones, where the header is full): that choice is remembered in the browser (`gns-theme` in localStorage; the analytics event is `theme_set`). The colours are variables at the top of `index.html`: `:root, .viewer` hold the dark set, `:root[data-theme="light"]` the light set, and the swipe-through poster view (`.viewer`) stays dark in both. A tiny script in each page's head sets `data-theme` before anything paints, so there is no flash. `privacy.html`, `terms.html`, `contact.html` and the pages `scrapers/seo.py` writes follow the same saved choice or device setting but have no button. To start new visitors in dark whatever their device says, change the fallback in those head scripts.

**Add to calendar and the installable app.** The calendar icon on a saved show, in the swipe view and on a plan opens a small menu: **Google Calendar** (a prefilled link) or **Apple, Outlook, other** (a `.ics` file made in the browser by `calendar.js`: India time, 2 hours long, 3 for sports, a show with no time becomes an all-day entry). The file carries reminders (the day before, and 3 hours before; 9 am the day before for an all-day entry), so the phone's own calendar does the reminding whether the site is open or not. **Add all to calendar** on the Wanna Go row saves every saved show in one file. The `/shows/` pages get an "Add to calendar" Google link per date (`gcal_url` in `scrapers/seo.py`). The site is also an installable app: `manifest.webmanifest`, the icons (`icon-192.png`, `icon-512.png`, `icon-maskable-512.png`, `apple-touch-icon.png`, the logo's ticket on black) and `sw.js`, a service worker that always asks the network first and only falls back to its saved copy of the page, `calendar.js` and the listings when there's no signal (it ignores Firebase, Analytics and every other site). A slim **"Get gigsnshows on your phone"** strip sits above the header (hide it with the ×; it stays away for 30 days and once the app is installed): on a phone it opens Chrome's install prompt, or the Share > Add to Home Screen steps on iPhone; on a computer it shows a QR code (`qr-install.svg`, which opens `/?install=1`) so people can scan it with their phone. After someone saves their first show, a small one-time "Add to your home screen" bar appears on phones (30 days quiet after "Not now"). "Get the app" in the footer does the same. `gigsnshows.com/?install=1` opens the install steps directly, handy for posts and the QR code. Push notifications are not built: they need a server holding a private key, and on iPhone only work for an installed app. Analytics events: `add_to_calendar` (method google / ics; count and via for the whole list), `install_prompt` (result), `install_help` (method), `app_installed`.

**Daily picks signup is currently hidden.** In `index.html`, `NEWSLETTER_USERNAME` is empty (13 Oct 2026) so the footer link and dialog don't show; set it back to `"gigsnshows"` once `send_daily.py` is scheduled with the Buttondown key.

**Daily picks email** (Buttondown). The site's signup is for the daily email: every morning, per city, Tonight / Tomorrow / Coming up / Just announced (`python3 digest.py --daily`, previews in `build/digest/daily/`; festive nights are capped so garba doesn't fill it). `send_daily.py` builds it and creates a **draft** in Buttondown (`--send` sends it; `--dry-run` only builds it); it reads `BUTTONDOWN_API_KEY` from the environment (on the server: `~/.buttondown.env`, never in this repo), refuses to run twice a day, from listings older than 6 hours, or when fewer than 4 cities have enough on. The signup tags are `daily` and `city-<name>`. The weekend version below is the same builder without `--daily`.

**Weekly picks email** (Buttondown). `digest.py` builds it from `data/events.json` (`python3 digest.py`, into the git-ignored `build/digest/`): for each city with at least three shows on the coming weekend, the best picks for the weekend (the best one first, mixed across kinds of show and venues, favouring the featured venues, penalising sports, morning events and meetups), early next week and just announced; `<city>.html` is a preview of one city's email. It also writes `buttondown.json` / `buttondown.html`: ONE email for everyone, with each city's block wrapped in `{% if subscriber.metadata.city == "Mumbai" %}`-style conditions (Buttondown renders them per subscriber when sending, so a subscriber gets only their own city, about 15 KB; anyone else, or a city with too little on, gets the highlights from the six biggest cities). The signup is in `index.html`: set `NEWSLETTER_USERNAME` (the Buttondown username) to switch on the footer "Weekly picks" link, an envelope in the header beside the category tabs (hidden once someone has signed up) and a dialog that posts the email, `metadata__city` and tags (`weekly`, `city-<name>`) to Buttondown's public embed-subscribe address; Buttondown does the confirmation email. The site never stores the address. There is no postal address in the footer, on purpose. Events: `newsletter_open`, `newsletter_signup`, `newsletter_dismiss`. Nothing sends the weekly one automatically: paste `buttondown.json`'s subject and body into a new Buttondown email (fancy/HTML mode) and send yourself a test first.

Shared links point to `/s/<id>`, a tiny page per show that the collector writes (`scrapers/sharepages.py`) so WhatsApp and other apps preview the link with the show's poster, title, date and venue; it forwards straight to the show on the dashboard. Pages are kept for 30 days after the show.

**Log in with a mobile number** (Firebase): optional. The account icon in the top bar texts a one-time code (Firebase Authentication, with an invisible reCAPTCHA); once logged in, the Wanna Go list, interests and For you history are kept in one Firestore document per person (`users/<uid>`) and merged with what the browser already had, so they follow the person to any device. Logging out keeps them in the account; **Delete my account** removes the number and the document. It stays switched off until `FIREBASE_CONFIG` at the top of the login section of `index.html`'s script is filled in. Firebase setup: create a project, add a Web app (its config goes into `FIREBASE_CONFIG`), enable **Authentication → Phone** (and **Anonymous**, for plans and lists), add `gigsnshows.com` under Authentication → Settings → Authorised domains, set the SMS region policy to allow India only, create a **Firestore** database (region `asia-south1`, Mumbai) and publish `firestore.rules` under its Rules tab. The web config is public by design: what protects the data is the rules.

`privacy.html` is the privacy policy the login and footer link to; people reach us through `contact.html`, a form that Web3Forms forwards to the inbox set up with its access key (`WEB3FORMS_KEY` in that file), so no address appears on the site. Analytics events: `login` / `sign_up` (method), `delete_account`.

**Analytics** (Google Analytics 4): set `GA_MEASUREMENT_ID` at the top of the `<script>` in `index.html`. Visitors get a small notice asking before analytics cookies are set (Consent Mode; ad storage is always off); until they say OK, Google only receives cookie-free pings. Local testing (`localhost`) is never sent. Besides page views it sends these events, with parameters: `city_view` / `choose_city` (city), `view_tab` (tab), `filter_genre` (genre), `search` (search_term), `open_show` (row — which row a show was opened from), `swipe_view_open` (from), `ticket_click` (platform, item_name), `wanna_go` (item_name), `share` (method, item_id), `onboarding` (result), `set_interest` (interest), `shared_link_open` (status), `not_for_me` (item_name). To see the parameters in GA's reports, register them under Admin → Custom definitions.

A show disappears from the page the moment its start time passes (or at the end of the day, if no time is listed) — the page re-checks every minute.

Every card has a share button. On a phone it opens the native share sheet; on a laptop it offers WhatsApp or Copy link. The shared link (`?event=<id>`) opens the dashboard with that show pinned at the top under "Your friend wants to go". The **Music/Theatre/Sports/Stand-up** tabs still give the old single-category, date-bucketed view for deep links like `?tab=comedy`.

## 1. See it locally

```bash
python -m http.server 8000
```
Open http://localhost:8000. Until you've run the collector it shows sample listings and says so.

## 2. Pull real listings

```bash
pip install -r requirements.txt
pip install playwright && playwright install chromium   # for sites that render in the browser
python run.py
```
Then reload the page. Each source prints how many events it found; `--dry-run` shows counts without writing, `--only District` runs one source.

What to expect on the first run, based on how each site is built:

| Source | Works with | Notes |
|---|---|---|
| District | plain fetch | Server-rendered listing pages per category and city. Reliable. |
| NCPA | plain fetch | WordPress. Reliable. Mumbai only. |
| thumpN | browser | Home page needs rendering to list event links; event pages are then read directly. |
| Skillbox | browser | Fully browser-rendered. |
| NMACC | browser | Fully browser-rendered. Mumbai only. |
| Prithvi Theatre | plain fetch | The site's own schedule feed (plays, concerts, poetry nights; talks and screenings left out). Mumbai only. |
| The Piano Man | plain fetch | One list per club (Safdarjung, Saket, Gurugram); each show's page adds its description and price. Delhi only. |
| BookMyShow | browser | Also blocks automated requests; expect this one to need tuning or to fail. |

If a browser-rendered source returns 0 events, open its URL in a normal browser, confirm the listing path is still right, and check what the event links look like (adjust `link_pattern` in `sources.yaml`).

## 3. Publish a shareable URL (GitHub Pages)

1. Create a GitHub repo and push this folder.
2. Settings → Pages → Source: *Deploy from a branch*, `main`, `/ (root)`.
3. Actions tab → enable workflows. Run "Refresh listings" once manually to seed it.
4. Your dashboard is at `https://<you>.github.io/<repo>/`.

This site lives at **https://gigsnshows.com** (repo `gigsnshows/gigsnshows`, domain DNS at GoDaddy pointing to GitHub Pages).

**Collectors.** Different sites refuse different machines, so each source's `runs_on` in `sources.yaml` says where it's read:
- **The AWS server** (Lightsail, Mumbai, `65.0.208.93`) reads everything except BookMyShow at 09:20, 13:20 and 17:20 IST (each run takes about 35 minutes, so with the Mac's BookMyShow run every source is fresh by 10am, 2pm and 6pm): `collect.sh` from a clone at `~/gigsnshows`, scheduled by the `ubuntu` user's crontab (wrapped in `flock -n /tmp/gns-collect.lock`, so a manual run and a scheduled one can't overlap), log in `~/collect.log`. District refuses GitHub's servers but accepts this one. BookMyShow refuses it (and GitHub) by address, so the server reads BookMyShow through a proxy of Indian home-broadband addresses instead, as a second collector: `COLLECTOR=proxy collect.sh` from its own clone at `~/gigsnshows-proxy`, at 07:00, 11:00 and 15:00 IST (done before the main runs, so the two never share the machine), lock `/tmp/gns-proxy.lock`, log `~/collect-proxy.log`. It reads only sources with a `proxy:` setting, using the proxy URL in `~/.gigsnshows.env` (`BMS_PROXY=http://user:password@host:port`, kept on the server, never in the repo). Through the proxy each page is loaded without its pictures, fonts, styling, scripts or other sites' requests (BookMyShow writes its event data into the page itself), falling back to the full page only when the data isn't there, and each run logs the proxy data it used, since the proxy bills by data.
- **The Mac** reads BookMyShow only (it refuses cloud servers, AWS included) at 08:20, 12:20 and 16:20 (65 to 90 minutes each, so it lands before the server's run), or on wake if asleep: `collect-local.sh` from `~/.gigsnshows-collector`, scheduled by `~/Library/LaunchAgents/com.gigsnshows.collect.plist`, log in `~/Library/Logs/gigsnshows-collect.log`. To stop it: `launchctl bootout gui/$(id -u)/com.gigsnshows.collect`. While the Mac is shut, BookMyShow's shows stay as last collected.
- **GitHub Actions** ("Refresh listings") is now a manual backup only.

**Khar Comedy Club** (`parser: kcc`) reads the club's own show list: its site's `config.js` names a published Google Sheet ("Show list live from Google Sheet", in the site's footer), and the parser keeps only what the site shows (rows marked *On website: Yes*, minus the titles `config.js` hides, minus workshops and wellness classes). Weekly shows (*Every Mon, Tue, Wed*) are listed for the next two weeks; two times on one night become two entries; tour stops in other cities take their city and venue from `config.js`. The club has one stage, so `run.py` treats the same club, night and start time as one show whatever each platform calls it (`ONE_STAGE`).

**G5A Warehouse** (`parser: g5a`) reads warehouse.g5a.org/calendar/, which links every upcoming date of every programme (`/calendar/<slug>/?occurrence=YYYY-MM-DD`); each of those pages carries a schema.org Event. The parser keeps programmes whose event category is theatre, music, comedy or dance, and skips Cinema House screenings, talks, open rehearsals and workshops (the site lists live shows only). The site writes price "0" on every event, paid passes included, so the price is left blank, and the venue is named G5A Warehouse, Mahalaxmi. It is marked `quiet`: weeks with nothing on are normal, so the health check only notes three straight weeks of empty reads.

**Reports, terms and abuse protection.** Every plan, night and shared list has a **Report** button (reason + optional note): it emails you through the same Web3Forms inbox as the Contact page, with the plan or list's link and id, no reporter details, and the person who made it isn't told. To take something down, delete its document in the Firebase console (Firestore → Data → `plans/<id>` or `lists/<id>`, plus its `replies` / `members` if you want them gone too); the page then says the plan was deleted. `terms.html` holds the plain-English terms (linked from the footer and the login sheet): not legal advice, worth a lawyer's read before money moves. Limits already in place: SMS only to India (Authentication → Settings → SMS region policy), Firestore rules that cap every field (`firestore.rules`), Firebase's default of 100 new anonymous accounts per hour per IP address, and the Google Cloud budget alert.

**App Check** (proves a request comes from the real site, so scripts can't create accounts, send paid login texts or fill the database): `APP_CHECK_SITE_KEY` in `index.html` (empty = off) takes the public site key of a reCAPTCHA Enterprise ("Fraud Defense") key for gigsnshows.com (Google Cloud project `gigsnshows`, label `gigsnshows`, made 8 Oct 2026), registered under Firebase console → App Check → Apps → the web app → Fraud Defense. It uses `ReCaptchaEnterpriseProvider`; there is no secret to keep. Roll-out order: register, put the key in `index.html`, let real use run, check App Check → APIs → Authentication shows requests as **verified**, and only then click **Enforce** for Authentication. Once enforced, scripts without a token (including REST tests that sign in anonymously) are refused; localhost doesn't load App Check. Not turned on: reCAPTCHA SMS defence (needs Firebase JS SDK 11+, the site uses 10.12).

**Search pages** (`scrapers/seo.py`, rebuilt by every collector run). The dashboard is one JavaScript page, which Google reads poorly, so the collector also writes plain HTML: `/shows/<name>-<id>/` (one page per show in a city, with every date and venue it runs and schema.org Event data), `/<city>/` and `/<city>/<category>/` (what's on, soonest first), `/cities/`, `sitemap.xml` and `robots.txt`. Pages for shows or cities that have gone are deleted (`seo-manifest.json` lists what's generated). The per-show share pages in `/s/` are for link previews only and are `noindex`. The home page carries a canonical tag and a link to `/cities/`. To look at them, open `/mumbai/` or any show page; the sitemap is at `/sitemap.xml`. Google Search Console (property `https://gigsnshows.com/`, verified with `googledb661ed3c526b2e1.html`: don't delete that file) is where to watch indexing; the sitemap was submitted there on 7 Oct 2026.

**Health check.** Every collector run records what each source returned in `data/health.json` (`health.py`). The scheduled **Health check** workflow (08:30 and 18:30 IST, after the collectors) reads that and the live site, and **fails the run when something is wrong, which makes GitHub email you**. Errors: a source that returned nothing or well under half its usual count, a collector that has stopped (a server-read source not refreshed for 20 hours, BookMyShow not for 4 days: the Mac must be awake sometimes), all listings together down by 30%, the home page or listings file unreachable or stale, the HTTPS certificate under a week from expiring, or the database refusing reads. Smaller things (a dip in a count, empty cities, BookMyShow quiet for 2 days, a certificate under 3 weeks) only appear in the run's summary. To see everything, open Actions → Health check → the latest run. To test that alerts reach you: Actions → Health check → Run workflow → tick "Fail on purpose". Run it by hand any time with `python health.py check`. Thresholds are the constants at the top of `health.py`.

A source that returns nothing keeps its last known shows rather than vanishing. Both collectors upload with the repo deploy key `~/.ssh/gigsnshows_deploy`; if one finds the other uploaded first, it merges its fresh results into the newer listings (`run.py --remerge`) instead of overwriting them.

Friends get their own city with a link like `…/?city=delhi&tab=comedy`, or share a single show from its card.

## 4. Adding a source

Open `sources.yaml` and add a block. Three common shapes:

**A site whose pages carry schema.org Event data** (most ticketing sites; check by viewing page source for `application/ld+json`):
```yaml
- name: Insider
  parser: jsonld
  url: https://example.com/{city}/{category}
  cities: {Mumbai: mumbai, Delhi: delhi}
  categories: {music: music, comedy: comedy}
```

**A venue site that lists events with links to each event's page:**
```yaml
- name: Prithvi Theatre
  parser: detail_pages
  link_pattern: /event/
  default_category: theatre
  urls:
    - {url: https://example.com/whats-on, city: Mumbai}
```

**A page that only fills in with JavaScript:** add `render: true` to either shape.

If a site has its own layout and none of that works, add a parser function in `scrapers/parsers.py` (the `district` and `ncpa` ones are short examples) and reference it by name.

**Not missing concerts (sitemap readers).** A listing page shows only part of what a site sells: District's pages cap at 24 shows per city and kind (A. R. Rahman's Wonderment Tour was on none of them), BookMyShow's city pages gave about 60 music and comedy shows against 5,000+ event pages in its sitemap, and NCPA's home page missed about a third of its calendar. So three sources are also read from the site's own sitemap of event pages, each in `scrapers/parsers.py`: **District** (`district_sitemap`: `cdn.district.in/sitemap/event-detail-pages.xml`, page JSON-LD, category from the title), **BookMyShow** (`bms_sitemap`, on the Mac: `in.bookmyshow.com/sitemap/events-synopsis.xml`, concert-like slugs only, 10 s between pages as its robots.txt asks) and **NCPA** (`ncpa_sitemap`: event pages changed in the last 90 days, keeping music, theatre and comedy, not talks or screenings). NMACC also reads its sitemap now. District and BookMyShow remember the pages they've read in `data/district_pages.json` and `data/bms_pages.json` (read again only if new, or a show's page changed or is 10 days old) and read at most `max_pages` new ones per run, **well-known acts first** (the `watch:` list in `sources.yaml`: Rahman, Diljit, Arijit and about 50 more), so the first few runs fill the memory. For a big first fill, set `SITEMAP_MAX_PAGES=300` in the environment when running `run.py`. Each run records pages listed / still unread in `data/health.json` (`coverage`); the health check fails if a well-known act's page is still unread. The audit that found these gaps: compare each site's sitemap with `events.json`. **What counts as a show on a sitemap page:** a title that names the kind (concert, tour, comedy, garba, gigs...), or a title ending "...Live" / "Live in <City>" whose description says laughter (comedy) or music (`_show_kind`); other titles are left out because District also sells water parks and classes. **Which city:** the venue's address, then the title; failing both, the nearest listed city within 35 km of the venue's map position (`cities.nearest_city`), and a title ending "Live in <City>" wins over an address that merely mentions a highway to another city. A page remembered as "not a show" is read again whenever `DISTRICT_RULES` / `BMS_RULES` (in `parsers.py`) is raised: raise it whenever these rules change. To audit what's still skipped: list the pages in `data/district_pages.json` with an empty `"e"` and look for show-like slugs.

**Dates.** A date written year-month-day ("2026-11-01") used to be read day-first as 11 January, so any show whose day was 12 or less landed on the wrong date or in the past and was dropped (this hid the Rahman show, SikTh in Mumbai and more). `parse_date` reads year-first dates year-first now; `tests/test_parse_date.py` covers it (`python -m pytest tests`).

**Cities:** every show is filed under the city its own venue or address names (`scrapers/cities.py`), not the city page it was found on — the sites' city pages mix in shows from elsewhere. Neighbourhoods and nearby towns roll up to their metro (Thane → Mumbai, Gurgaon → Delhi). A city shows up in the dropdown as soon as any source lists a show there. To make sure a city's own pages get read, add it to the `cities` map of each source in `sources.yaml`; if its name isn't recognised yet, add it to `CITIES` in `scrapers/cities.py`.

## 5. Weekly email (optional, opt-in only)

Nothing is sent by default. Make a free list on Buttondown or Substack, paste the signup link into `SIGNUP_URL` at the top of the script in `index.html`, and the "Get the weekly picks" button appears. You write the picks yourself.

## A note on scraping

None of these sites offer public APIs, so this reads their public pages. One run a day is polite; check each platform's terms if you plan to share the page widely.


## Movies

Films in cinemas live in `data/movies.json`, apart from the dated shows: a film runs every day for weeks at dozens of
cinemas, so it's one entry per film per city with a link to each platform that sells it (see `movies.py`).
District's city pages (`/movies/<city>-movie-tickets`, read on the server) carry every film now showing or open for
advance booking, with genres, languages, certificate, running time, release date and trailer; BookMyShow's
`explore/movies-<city>` (read on the Mac) adds its link to the same films and any film District doesn't have. The same
film on both is matched by title, ignoring case, punctuation and format notes. Each run replaces a platform's films
for the cities it read; a short read only adds. The site shows them in the Movies tab (Now showing, Coming soon, by
language) and an "In cinemas" row on the home page; they stay out of the dated rows (Tonight, This weekend). Search finds
them by title, genre, language or city ("movie", "film" or "cinema" lists them all). For search engines,
`scrapers/seo_movies.py` writes a page per film per city (`movies/<city>/<film>/`, with Movie markup, FAQs and a link to
each platform), a page per city (`movies/<city>/`) and `movies/`, all in the sitemap; a film's page goes when no
platform lists it in that city any more.
