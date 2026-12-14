# Nookmark

Paste links to saved Instagram/TikTok reels about dream homes, furniture and layouts. Nookmark fetches basic details, sorts each item into a category with an LLM, lets you add prices, and exports a categorised Excel sheet.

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

Code changes reload automatically: `backend/app` and `frontend/src` are mounted into the containers.

## Chrome extension

1. Start the backend (`docker compose up`).
2. Open `chrome://extensions`, turn on **Developer mode**, click **Load unpacked**, pick the `extension/` folder.
3. On any page with a reel, click the Nookmark icon, drag a box around an item, pick your country, then **Confirm**, then **Save**.
4. Open a shop link, go to the product you want, click the Nookmark icon again: it reads the product's name, price and currency from the page (standard product data, meta tags or microdata) and attaches them to a saved item. If the page has no readable price, you type it. Prices come from the shop page or from you, never from the AI. A page with several marked-up prices (search or category results) is not treated as a product page, so you get the selection box there.

## Web app

http://localhost:5180 lists your saved items with their screenshot, type, brand, price and shop link. Filter by product type, edit (name, type, brand, price, currency, shop link) or delete. Edits are checked in the browser first and only the changed fields are sent; the API checks them again. Shop links are shown only if they are `https://`.

Permissions: `activeTab` (screenshot only the tab you clicked the icon on, only after you click), `scripting` (show the selector), `storage` (remember your country), and network access to `http://localhost:8100` only. The screenshot is cropped in your browser and sent only after you press Confirm.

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

## Configuration

Copy `.env.example` to `.env` for local settings. `.env` is git-ignored; never commit secrets.

## API

| Method | Path | Purpose |
|---|---|---|
| GET | `/health` | API and database are up |
| POST | `/items` | Save a pasted link (optional title) |
| POST | `/items/screenshot` | Save an identified item: `image`, `country`, `identification` (JSON from `/identify`), optional `source_url` |
| GET | `/items?product_type=` | List items, newest first, optional product type filter |
| GET | `/items/{id}` | One item |
| GET | `/items/{id}/image` | The item's cleaned screenshot (JPEG) |
| PATCH | `/items/{id}` | Change title, item name, product type, brand, price or shop link (only fields sent) |
| DELETE | `/items/{id}` | Delete an item |
| GET | `/items/export` | Excel export (not built yet: returns 501) |
| POST | `/identify` | Upload a screenshot (`image`) and `country` (MY/SG): returns what the product is, plus Shopee/Lazada/IKEA search links |
