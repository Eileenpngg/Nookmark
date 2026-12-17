# Nookmark

While watching a home or furniture reel, drag a box around an item. Nookmark identifies it with a vision model, gives you shop searches (Shopee, Lazada, IKEA for Malaysia or Singapore), and saves it. Attach the real price and link from the shop page, then export everything to Excel, grouped by product type with totals per currency. Prices and links always come from a shop page or from you, never from the AI.

Input is pasted links only. Nookmark never logs in to Instagram or TikTok and never scrapes accounts.

## Stack

- **Backend:** FastAPI, SQLAlchemy, SQLite (PostgreSQL later), Python 3.14, managed with [uv](https://docs.astral.sh/uv/)
- **Frontend:** React + TypeScript, built with Vite. A thin client: all logic lives in the API.
- **Runtime:** Docker Compose. Both containers run as non-root users.

## Run it

```bash
docker compose up --build
```

| What | URL |
|---|---|
| App | http://localhost:5180 |
| API | http://localhost:8100 |
| API docs (Swagger) | http://localhost:8100/docs |

Code changes reload automatically: `backend/app`, `frontend/src` and `frontend/public` are mounted into the containers.

### Accounts

Open http://localhost:5180 and **Create an account** (email + password, at least 8 characters). Log in to the extension with the same email and password.

Upgrading from the access-token version? Those accounts are removed (they had no password) but your items are kept. Sign up, then take them back:

```bash
docker compose exec backend python -m app.users claim-unowned you@example.com
```

Other account tasks (run by whoever runs the server): `list`, `reset-password you@example.com` (asks for the new password and signs out every session), `script-token you@example.com` (a 30-day token for scripts like `accuracy.collect`).

## Chrome extension

1. Start the backend (`docker compose up`).
2. Open `chrome://extensions`, turn on **Developer mode**, click **Load unpacked**, pick the `extension/` folder.
3. Right-click the Nookmark icon → **Options**, log in with your Nookmark email and password.
4. On any page with a reel, click the Nookmark icon, drag a box around an item, pick your country, then **Confirm**, then **Save**.
5. Open a shop link, go to the product you want, click the Nookmark icon again: it reads the product's name, price and currency from the page (standard product data, meta tags or microdata) and attaches them to a saved item. If the page has no readable price, you type it. Prices come from the shop page or from you, never from the AI. A page with several marked-up prices (search or category results) is not treated as a product page, so you get the selection box there. Lazada puts no price in its product data, so on Lazada product pages the sale price is read from the page itself (not the crossed-out original price or "you may also like" prices); the currency comes from the site (`.sg` = SGD, `.com.my` = MYR).

Permissions: `activeTab` (screenshot only the tab you clicked the icon on, only after you click), `scripting` (show the selector), `storage` (remember your country and the session token), and network access to `http://localhost:8100` only. Log-in happens in the extension's service worker: the password is never stored, and the session token is kept where the pages you visit can't read it. Log out ends the session on the server. The screenshot is cropped in your browser and sent only after you press Confirm.

## Web app

http://localhost:5180 asks you to log in, then lists your saved items with their screenshot, type, brand, price and shop link. Filter by product type, edit (name, type, brand, price, currency, shop link) or delete. **Export to Excel** downloads every item (not just the filtered ones). Edits are checked in the browser first and only the changed fields are sent; the API checks them again. Shop links are shown only if they are `https://`. You stay logged in with a session cookie; **Remember me** keeps it for 30 days, otherwise it ends when the browser closes.

## Tests

```bash
cd backend
uv run pytest
```

Tests use an in-memory database, never the real one.

Web app tests (Vitest + Testing Library, against a fake API). They need Node 22+, so run them in the container:

```bash
docker compose run --rm --no-deps frontend npm test
```

## Accuracy

How often identify gets the product right, measured on real screenshots with answers labelled by hand.

1. Save items with the Chrome extension as usual (attach the shop link if you find the exact product).
2. `cd backend && NOOKMARK_TOKEN=nm_... uv run python -m accuracy.collect` (token from `python -m app.users script-token you@example.com`): copies their screenshots into `backend/accuracy/images/` and adds rows to `backend/accuracy/cases.csv`. The answer columns stay empty, so labels aren't copied from the model.
3. Fill in each row: `true_type`, `must_words` (words a search phrase must contain to find the item: `;` = and, `|` = or, e.g. `basket; seagrass|rattan`), `true_brand` (`none` if no brand is visible).
4. `uv run python -m accuracy.run --label baseline`: runs the real model on every labelled screenshot (about 3 a minute on Groq's free tier; it waits when asked) and writes `backend/accuracy/runs/<date>-<label>.json` (summary) and `.csv` (each image).

Measured: type accuracy, how often the first search phrase (and any phrase) contains the right words, and brand: correct, missed, wrong, or **invented** (named a brand that isn't in the picture). Answers are cached by image and exact request settings, so re-runs are free and changing the prompt re-asks the model.

The screenshots are of other people's videos, so they stay on your machine (git-ignored); the labels and run results are committed.

### Results

Baseline, 16 Dec 2026, `qwen/qwen3.8-27b` on Groq, 20 hand-labelled screenshots of mixed products (14 home furniture/decor, 6 other: coffee machine, hair dryer, toothbrush, pan, guitar, ceiling fan). Run file: `backend/accuracy/runs/2026-12-16-baseline.json`.

| Measure | Result |
|---|---|
| Product type correct | 95% (19/20) |
| First search phrase contains the right words | 100% (20/20) |
| Brand correct (where a brand is visible, or correctly null) | 19/20 |
| Brand invented (named a brand that isn't in the picture) | 0 of 16 |

The one brand miss: the model read the product line printed on a hair dryer ("nanocare") as the brand, instead of "Panasonic" printed smaller on the handle. These labels only check the basic words (e.g. "sofa"), so the phrase score is close to its ceiling; a stricter label set with visible colour and material is next.

## Security

What's in place, and how each part is tested. Attacks tried by hand, and what they found, go here too.

| Risk | Defence | Tests |
|---|---|---|
| Someone else reads, edits or deletes your items | Every route except `/health` needs a session. Queries only ever return the caller's items; another user's item id gives 404, the same as a missing one. | `test_auth.py` |
| A stolen copy of the database is used to sign in | Passwords are stored as Argon2id hashes (slow and memory-hungry on purpose, RFC 9106 settings). Session tokens are 256-bit random and stored only as SHA-256 hashes: a fast hash is enough for random tokens. | `test_auth.py` |
| Password guessing | 5 wrong passwords per email from one address, 20 per address, or 20 per email in 15 minutes, then 429. Wrong email and wrong password give the same answer, checked against a dummy hash so they take about as long. Passwords: 8 to 128 characters, no composition rules (NIST SP 800-63B). | `test_auth.py` |
| A script in the page steals the session | The web app's session is an HttpOnly cookie: page scripts can't read it. `Secure`, `SameSite=Lax`. | `test_auth.py` |
| Another website acts for you (CSRF) | A request signed in by cookie that changes something must carry the web app's `Origin`; log-in and sign-up from other sites are refused too. Token requests (extension, scripts) aren't sent by the browser automatically, so they don't need it. CORS allows only the web app's origin. | `test_auth.py` |
| A stolen or old session | Sessions expire (30 days; 1 day without Remember me) and log-out deletes them on the server. Changing a password signs out every session. | `test_auth.py` |
| A big vision bill (a script, a leaked token, many users) | Per user: 5 model calls a minute and 50 per 24 hours. Everyone together: 300 per 24 hours. The same screenshot is answered from a cache. A call is recorded before the limits are checked, so two requests at once can't both slip past the limit. Failed model calls don't count. | `test_limits.py` |
| Image bombs and huge uploads | 5 MB cap, read at most 1 byte past it. Pixel count checked from the header before decoding. Only PNG, JPEG and WebP by content. Re-encoded to JPEG, which drops hidden data and GPS metadata. | `test_images.py` |
| Formulas in the Excel export | Text is always written as text, so `=HYPERLINK(...)` in an item name can't run. | `test_export.py` |
| Links to scripts (`javascript:`) | The web app only renders `https://` links; the API validates shop links. | `App.test.tsx` |
| Pages reached through the reel-link reader | TikTok/Instagram allow-list, no redirects followed, size and time limits. | `test_links.py`, `test_fetch.py` |

Limits are set in `.env` (`IDENTIFY_PER_MINUTE`, `IDENTIFY_PER_DAY`, `IDENTIFY_ALL_USERS_PER_DAY`).

## Configuration

Copy `.env.example` to `.env` for local settings. `.env` is git-ignored; never commit secrets.

## API

All routes except `/health`, `/auth/signup` and `/auth/login` need a session: the web app's cookie, or `Authorization: Bearer <token>` (extension, scripts). Without one they return 401. You only ever see your own items: someone else's item id gives 404, the same as an id that doesn't exist.

| Method | Path | Purpose |
|---|---|---|
| GET | `/health` | API and database are up (no log-in needed) |
| POST | `/auth/signup` | `email`, `password`, `remember`: create an account and log in (sets the session cookie) |
| POST | `/auth/login` | `email`, `password`, `remember`, `client` (`web` sets a cookie; `extension` returns a `token`) |
| POST | `/auth/logout` | End this session on the server |
| GET | `/auth/me` | The logged-in account's email |
| POST | `/items` | Save a pasted link (optional title) |
| POST | `/items/screenshot` | Save an identified item: `image`, `country`, `identification` (JSON from `/identify`), optional `source_url` |
| GET | `/items?product_type=` | List items, newest first, optional product type filter |
| GET | `/items/{id}` | One item |
| GET | `/items/{id}/image` | The item's cleaned screenshot (JPEG) |
| PATCH | `/items/{id}` | Change title, item name, product type, brand, price or shop link (only fields sent) |
| DELETE | `/items/{id}` | Delete an item |
| GET | `/items/export` | Excel download: sheet "Items" grouped by product type with a subtotal per currency, sheet "Totals" per type and per currency. Currencies are never added together. Text is always stored as text, so a name like `=HYPERLINK(...)` can't become a formula. |
| POST | `/identify` | Upload a screenshot (`image`) and `country` (MY/SG): returns what the product is, plus Shopee/Lazada/IKEA search links. Limited per user (429 with `Retry-After`); the same screenshot again is answered from the cache, free. |
