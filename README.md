# Jeuksou 著數碼: promo code wallet updater

A Python script that reads public promo-code pages every few days, adds any new codes to your wallet and expires old ones. Then it builds the 著數碼 page in English, 繁體中文 and 简体中文. It doesn't use Claude or any other AI.

## How it works

1. **Read.** `scraper.py` opens each page in `sources.json` and looks for codes, the discount, the end date and the card a code needs.
2. **Merge.** New codes are added to `data/deals.json`. Codes you typed in by hand are never rewritten.
3. **Expire.** A code past its end date becomes Expired. An auto-found code no page has listed for 21 days becomes Expired too, but only if its page loaded on that run. If a page lists it again, it comes back.
4. **Build.** `build.py` reads the Worked / Didn't work votes from the live site, puts everything into `template.html` and writes `public/index.html` and `public/ids.json`. It also draws the QR code for the Share sheet and copies the link-preview picture to `public/og.png`.
5. **Publish.** GitHub runs steps 1 to 4 every 3 days and saves the result. Cloudflare Pages publishes it.

Safety stops: the run goes red, and the live page stays as it was, when the tests fail, when more than a quarter of the pages that loaded before don't load (pages that have never loaded are listed as "remove these" and don't count), or when the built page looks broken (a missing marker in `template.html`, fewer than 100 live deals, or a page under 150 KB).

```
sources.json        the pages to read (add or remove pages here)
data/deals.json     every code: the ones typed in by hand plus anything new the scraper finds
data/perks.json     card perks for the Perks tab (Visa Infinite, World Elite, Amex Platinum…), edited by hand
data/programs.json  hotel and airline programmes for the Perks tab: tiers, point transfers, status links (edited by hand)
scraper.py          fetches the pages, finds codes, end dates and cards, updates data/deals.json
build.py            turns data/deals.json into public/index.html (the wallet page) and public/ids.json
tests/              checks for both scripts, with small saved sample pages in tests/fixtures/
requirements.txt    the Python packages it needs, with exact versions
template.html       the page design (style, layout, the three languages)
icons/              the home-screen app icon, and the link-preview picture (og.png, made from og.html)
update.sh / .bat    runs both scripts in one go
.github/workflows/  runs everything on GitHub every 3 days and publishes the page
```

## Run it on your computer

You need Python 3.9 or newer.

```
pip install -r requirements.txt
python -m pytest -q      # check the code works (takes a second)
node --test tests-js/*.test.js   # check the vote service (needs Node 20 or newer; optional)
python scraper.py        # read the pages and update the codes
python build.py          # write public/index.html
```

Open `public/index.html` in any browser. It works offline, and on a phone you can save it to your home screen.

Useful options:

- `python scraper.py --dry-run` shows what would be added without saving anything.
- `python scraper.py --file saved_page.html --site klook` tests the code finder on a page you saved from your browser. It prints each code with its discount, end date and card.
- `python scraper.py --triage` lists the 20 untested Hong Kong codes most worth trying at checkout: official pages first, then codes listed by more pages, with an end date, seen most recently.
- `python scraper.py --cleanup` tidies `data/deals.json` without reading any page (for example after you delete a page from `sources.json`).
- `python build.py --no-votes` builds without reading the votes.

## How to add a source

Open `sources.json` and copy a block. Each block is one page:

```
{
  "url": "https://hk.trip.com/blog/trip-com-promo-code/",
  "site": "trip",
  "cat": "Hotels",
  "official": true,
  "region": "hk"
}
```

- `url`: the page to read. The codes must be in the page text, not behind a "Show code" button.
- `site`: the shop's key from `data/deals.json` → `sites`. For a page that covers several shops, use `sites` instead: each key is a shop and each value is the words that name it on the page. A key that starts with `_` means "ignore this shop's codes".
- `cat`: the category new codes get.
- `official` (optional): `true` when it is the shop's or the bank's own page. Official pages are listed first.
- `region` (optional): `hk`, `sg`, `uk`, `eu`, `us`, `jp`, `kr` or `tw`. A date like `05/01/2027` is read as 5 January everywhere except on `us` pages, where it is 1 May.
- `card` (optional): for a bank's own page, the card every code on it needs, such as `"HSBC"`.

Then test it before you save: save the page from your browser and run `python scraper.py --file saved_page.html --site trip`.

To remove a source, delete its block. On the next run its auto-found codes become Expired (they come back if another page lists them).

## Add it to your phone's home screen

Once the page has a web link (see Option A below, `https://<project-name>.pages.dev`), open it on your phone:

- **iPhone (Safari):** tap Share, then **Add to Home Screen**.
- **Android (Chrome):** tap **⋮**, then **Add to Home screen** or **Install app**.

It shows up as **Jeuksou** with the 著 icon and opens full screen.

## Update every 3 days automatically

### Option A: GitHub + Cloudflare Pages (recommended, free, your computer can stay off)

1. Create a **private** repository on github.com and upload everything in this folder, including the hidden `.github` folder.
2. Go to **Actions**, open **Update Jeuksou** and press **Run workflow** once to check it works.
3. Sign up at dash.cloudflare.com (free). Go to **Workers & Pages → Create → Pages → Connect to Git**, pick the repository, leave the build command empty and set the output folder to `public`.

From then on GitHub runs the update at 09:00 Hong Kong time every 3 days and saves the new codes and page. Cloudflare publishes each update at `https://<project-name>.pages.dev` within about a minute. It runs on fixed days of the month (1, 4, 7 … 28). To change how often it runs, edit the `cron` line in `.github/workflows/update.yml`. For example, `0 1 * * 1,4` runs on Mondays and Thursdays.

Why these two: a private repository gets 2,000 free Actions minutes a month (this uses about 20), and GitHub only pauses schedules in public repositories. Cloudflare Pages has no bandwidth limit on static pages and allows commercial use, so ads or affiliate links later are fine.

If a run goes red, open it on the Actions tab to see which step stopped. Most often more than a quarter of the pages failed to load (a network problem or blocked requests); the log lists each page with the reason. The live page stays as it was until the next good run.

### Option B: Mac or Linux (cron)

Run `crontab -e` and add this line, changing the path to where you put this folder:

```
0 9 */3 * * /path/to/promo-scraper/update.sh >> /path/to/promo-scraper/update.log 2>&1
```

### Option C: Windows (Task Scheduler)

1. Open **Task Scheduler** and click **Create Basic Task**.
2. Set the trigger to **Daily** and **Recur every 3 days**.
3. Set the action to **Start a program** and pick `update.bat` in this folder.

## How the scraper decides what's a code

- A code is a 5 to 20 character word in capitals that mixes letters and digits (like `HSBC26H`) or is 6+ capital letters (like `WELCOMEHK`). It has to sit next to words like *code*, *coupon*, *promo*, 優惠碼 or 折扣碼, or be shown in bold or on a copy button.
- It reads the discount (`15%`, `HK$50`, `9折`) and the end date from the same line or the same table row. It understands `2026-11-30`, `30/11/2026`, `30 Nov 2026`, `Nov 30, 2026`, `2026年11月30日` and `11月30日`.
- A date only counts as an end date when it sits next to end words (*until*, *ends*, *expires*, *valid to*, 至, 止, 到期, 有效期, 截止), closes a range, or is in a table column headed Expiry / 有效期. "Posted", "updated" and "published" dates are ignored.
- A code that the page says has already ended is not added.
- New codes go in as **Untested** (`unconfirmed`) with an **Auto-found** tag. If the text names a bank, card, wallet or membership (HSBC, Citi, PayMe, Mastercard…), the code goes in as **Card only** (`restricted`) with that name in `card`.
- Their description is the original text from the page, so a Chinese page gives a Chinese description in every language. Coupon-site stats ("shoppers tried it at checkout") are never used as the description.
- Codes already in the wallet are never rewritten. The scraper only notes the date it last saw them and every page that lists them (`sources`).
- An end date read from a page is dropped again when the page no longer shows it, and the code comes back.
- Any code past its end date becomes **Expired**. An auto-found code that no page has listed for 21 days becomes Expired too, unless its page failed to load.

## Checked dates and votes

- When you have tried a code yourself, add `"checked": "2026-12-01"` (the day you tried it) to its block in `data/deals.json`. A hand-entered Ready or Card only deal with no `checked` date in the last 30 days is shown as **Worth a try** until you check it again.
- At each build, an Untested code with 2 or more "Worked" votes and no "Didn't work" votes is shown as **Ready**. A Ready or Card only code with 2 or more "Didn't work" votes, and more of them than "Worked", is shown as **Untested**. A **Worth a try** deal with 2 or more "Worked" votes in the last 30 days and no "Didn't work" votes is shown as Ready again. Votes never change `data/deals.json`. If the votes can't be read, the page is built without them.
- Votes count people, not taps: a phone that taps again replaces its earlier vote. The vote service needs a secret called `VOTE_SALT`: in the Cloudflare dashboard open the Pages project, then Settings, Variables and Secrets, and add `VOTE_SALT` (type Secret) with any long random text, for both Production and Preview. Without it, taps are not counted.

## Fixing things by hand

`data/deals.json` is plain text. Open it in any editor to:

- correct an auto-found code: change `status` to `active`, `restricted` or `avoid`, add `checked` with today's date, and rewrite `title`, `desc`, `cond` (plus `title_zh`, `desc_zh`, `cond_zh` for Chinese)
- delete a fake code: remove its `{ ... }` block
- change a region's top 10: edit the lists under `regions` (`world`, `hk`, `jp`, `kr`, `tw`, `sg`, `uk`, `eu`, `us`). Each category lists site keys best first, at most 10. A new region also needs its name in `regions` in both language blocks of `template.html`
- add a new shop: add it under `sites` with a `name`, `url` (the shop's own home page, shown on its card and used for the "Go to" link), `note`, `note_zh` and `color`, then add its page to `sources.json`

Only fill in 繁體 (`_zh`) fields. `build.py` converts them to 简体 automatically. If a mainland word comes out wrong, add it to `PHRASES` in `build.py`.

`data/perks.json` holds the card perks. The scraper never touches it, so check each perk's `url` still opens the right page now and then, update `checked`, and run `python build.py`.

## Limits worth knowing

- **It follows each site's robots.txt** and identifies itself as JeuksouBot. Pages that ask bots to stay away are skipped and show as "blocked by robots.txt".

- **It finds fewer codes than a person would.** Some sites hide codes behind a "Show code" button, load them with JavaScript, or block scripts entirely. Those pages show up as failed (✗) or return 0 codes. Add a different page for that shop in `sources.json`.
- **It can't test codes at checkout.** That needs a logged-in account and a real cart. Tap **Worked** or **Didn't work** in the wallet after you try one.
- **Entries marked `avoid` (fake codes, company-only rate numbers) stay in `deals.json` but are left off the page.** Use `python build.py --keep-avoid` to see them.
- **Codes from card-only and region-only deals still have those rules.** Check the conditions before you rely on a code.
- Source pages change their layout over time. If a page that used to give codes starts giving 0, open it in a browser and check that the codes are still in the page text.
- The dealhack.com pages for Europcar, Avis, Hertz, Expedia and Hotels.com in `sources.json` follow the same URL pattern as the working ones, but they weren't checked. Remove any that keep failing.
- The pages added in December 2026 (Trip.com HK, Expedia HK, HSBC, Amex, HK01, MoneyHero, Funliday, Grab, Olive Young, Airalo, Omio, Trip.com UK, MoneySavingExpert, Amtrak) were picked by reading them, but the scraper has not fetched them yet. After the first run, check the log: remove any that fail or show 0 codes.

## The link-preview picture

`icons/og.png` (1200 x 630) is the picture WhatsApp and other chat apps show beside a shared Jeuksou link. `build.py` copies it to `public/og.png` on every build. To change it, edit `icons/og.html`, open it in a browser window sized 1200 x 630, take a screenshot and save it as `icons/og.png`.

## Speed and offline

- **Fonts** are in `public/fonts/` (Manrope and IBM Plex Mono, Latin letters only). Chinese uses the phone's own font. Nothing is loaded from Google.
- **Offline**: `sw.js` keeps a copy of the page, fonts and icons on the phone. With no connection the app opens from that copy and shows "Offline: showing codes from <date>". A new page arrives on the next open. `build.py` copies `sw.js` to `public/sw.js` and writes the version into it; edit the one in the main folder, not the copy.
- **Lighter page**: codes that ended more than 30 days ago are left out of the page (they stay in `data/deals.json`), and so are fields the page never reads.
- `public/_headers` tells Cloudflare Pages how long to keep files and sets the security headers. If you ever add something loaded from another website (a script, picture or font), add that website to the `Content-Security-Policy` line or the browser will block it.
