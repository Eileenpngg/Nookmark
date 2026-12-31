from datetime import timedelta

import httpx2
import pytest
from sqlalchemy import update

from app import matching, shopping
from app.db import SessionLocal
from app.models import ShoppingCache
from app.safe_fetch import PhotoRefused
from app.shopping import _serpapi as real_serpapi
from tests.conftest import signed_in
from tests.test_matches import TAN, ColourEmbedder, jpeg

GOOGLE = "https://encrypted-tbn1.gstatic.com/shopping?q=tbn:"
COLOURS = {"tan": TAN, "near-tan": (205, 172, 150), "red": (220, 30, 30), "blue": (30, 40, 220),
           "green": (30, 200, 40)}


def item(name, n, source="Lamp Shop SG", original=None, **extra):
    """One Google Shopping result, shaped like SerpApi's (Dec 2026)."""
    found = {"position": n, "title": f"{name} globe chandelier", "product_id": str(1000 + n),
             "product_link": f"https://www.google.com/search?ibp=oshop&prds=productid:{1000 + n}",
             "immersive_product_page_token": f"token-{n}", "source": source,
             "price": "$120.00", "extracted_price": 120.0, "thumbnail": GOOGLE + name}
    if original:
        found["alternative_price"] = {"price": original, "extracted_price": 90, "currency": "US$"}
    return {**found, **extra}


PAGE = [item("red", 1), item("near-tan", 2, source="Overseas Lights", original="US$90"),
        item("blue", 3), item("tan", 4), item("green", 5)]


class FakeSerpApi:
    def __init__(self, results=PAGE, stores=None, error=None):
        self.calls = []
        self.results, self.error = results, error
        self.stores = stores if stores is not None else [
            {"name": "Someone Else", "link": "https://other.example/p/1"},
            {"name": "Lamp Shop SG", "link": "https://lampshop.sg/products/globe"},
        ]

    def __call__(self, params, client=None):
        self.calls.append(params)
        if self.error:
            raise shopping.ShoppingError(self.error)
        if params["engine"] == "google_shopping":
            return {"shopping_results": self.results}
        return {"product_results": {"stores": self.stores}}


@pytest.fixture
def google(monkeypatch):
    def download(url):
        name = url.removeprefix(GOOGLE)
        if name not in COLOURS:
            raise PhotoRefused("gone")
        return jpeg(COLOURS[name])

    monkeypatch.setattr(matching, "embedder", ColourEmbedder())
    monkeypatch.setattr(matching, "vectors", matching.VectorCache())
    monkeypatch.setattr(matching, "limit", matching.PerUserLimit(100, 60))
    monkeypatch.setattr(matching, "fetch_photo", download)
    fake = FakeSerpApi()
    monkeypatch.setattr(shopping, "_serpapi", fake)
    return fake


def find(client, query="globe chandelier", country="SG", **data):
    return client.post("/shopping/matches", files={"image": ("s.jpg", jpeg(TAN), "image/jpeg")},
                       data={"query": query, "country": country, **data})


def link(client, product_id="1001", query="globe chandelier", country="SG"):
    return client.post("/shopping/link", data={"query": query, "country": country, "product_id": product_id})


# --- Searching and ranking -----------------------------------------------------------------

def test_ranks_google_results_by_photo(client, google):
    response = find(client)
    assert response.status_code == 200
    body = response.json()
    assert [m["title"] for m in body["matches"]] == [
        "tan globe chandelier", "near-tan globe chandelier", "red globe chandelier"]
    assert body["found"] == 5 and body["local"] == 4 and body["compared"] == 5


@pytest.mark.parametrize(("names", "cut_off", "weak"), [
    (["red", "tan"], 0.85, False),  # one close match is enough, wherever it's ranked
    (["red", "blue"], 0.85, True),
    (["red", "blue"], 0, False),  # turned off
    ([], 0.85, False),  # nothing found is its own case
])
def test_weak_when_no_match_looks_like_the_screenshot(client, google, monkeypatch, names, cut_off, weak):
    monkeypatch.setattr(shopping.settings, "visual_auto_below", cut_off)
    google.results = [item(name, n) for n, name in enumerate(names, start=1)]
    assert find(client).json()["weak"] is weak


def test_details_are_googles_listing_and_the_token_stays_on_the_server(client, google):
    match = find(client).json()["matches"][1]
    assert match["source"] == "Overseas Lights" and match["price"] == "120.00"
    assert match["currency"] == "SGD" and match["original_price"] == "US$90" and match["local"] is False
    assert match["image"] == GOOGLE + "near-tan"
    assert "token" not in match and "token-2" not in str(match)


def test_malaysia_prices_are_in_ringgit(client, google):
    assert find(client, country="MY").json()["matches"][0]["currency"] == "MYR"


def test_local_only_leaves_out_listings_in_another_currency(client, google):
    body = find(client, local_only="true").json()
    titles = [m["title"] for m in body["matches"]]
    assert "near-tan globe chandelier" not in titles and titles[0] == "tan globe chandelier"
    assert all(m["local"] for m in body["matches"])


def test_the_description_counts_too(client, google, monkeypatch):
    monkeypatch.setattr(matching.settings, "match_text_weight", 2.0)
    body = find(client, description="blue chandelier").json()
    assert body["matches"][0]["title"] == "blue globe chandelier"


@pytest.mark.parametrize(("country", "where"), [
    ("SG", {"gl": "sg", "location": "Singapore", "google_domain": "google.com.sg"}),
    ("MY", {"gl": "my", "location": "Malaysia", "google_domain": "google.com.my"}),
])
def test_searches_the_users_country(client, google, country, where):
    find(client, country=country)
    assert google.calls == [{"engine": "google_shopping", "q": "globe chandelier", "hl": "en", **where}]


# --- One product, several shops ---------------------------------------------------------------

# --- The right brand first -------------------------------------------------------------------

def test_the_brand_comes_first_then_looks(client, google):
    google.results = [item("tan", 1), item("blue", 2, title="Simplus drip coffee maker"),
                      item("near-tan", 3), item("red", 4, title="SIMPLUS Coffee Maker")]
    titles = [m["title"] for m in find(client, names=["Simplus"]).json()["matches"]]
    assert set(titles[:2]) == {"Simplus drip coffee maker", "SIMPLUS Coffee Maker"}
    assert titles[2] == "tan globe chandelier"  # the rest still by looks


def test_a_brand_no_title_has_changes_nothing(client, google):
    assert find(client, names=["Niva"]).json()["matches"] == find(client).json()["matches"]


def test_more_of_the_typed_words_comes_first(client, google):
    google.results = [item("tan", 1), item("near-tan", 2, title="Ninja kettle"),
                      item("blue", 3, title="Ninja Luxe Café")]
    titles = [m["title"] for m in find(client, names=["ninja", "luxe", "cafe"]).json()["matches"]]
    assert titles == ["Ninja Luxe Café", "Ninja kettle", "tan globe chandelier"]


@pytest.mark.parametrize("title, names, count", [
    ("De'Longhi TrueBrew", ["DeLonghi"], 1),
    ("De Longhi TrueBrew", ["De'Longhi"], 1),
    ("La Pavoni Cellini", ["La Pavoni"], 1),
    ("Lego Ninjago set", ["Ninja"], 0),
    ("Ninja ninja NINJA", ["Ninja"], 1),  # repeating it doesn't help a listing
    ("Any title", ["--", ""], 0),
    ("", ["Ninja"], 0),
])
def test_names_in_a_title(title, names, count):
    assert shopping.names_in(title, names) == count


@pytest.mark.parametrize("names", [["x" * 61], ["a"] * 11])
def test_names_are_limited(client, google, names):
    assert find(client, names=names).status_code == 422
    assert google.calls == []  # refused before a paid search


def listing(n, source, price, title="Globe Lamp", name="tan", product_id="77", **extra):
    return item(name, n, source=source, title=title, extracted_price=price, product_id=product_id, **extra)


def test_a_product_takes_one_slot_and_lists_its_shops_cheapest_first(client, google):
    google.results = [listing(1, "Shop A", 90), listing(2, "Shop B", 120), listing(3, "Shop A", 150),
                      item("red", 4), item("blue", 5), listing(6, "Shop C", 60, title="globe  LAMP"),
                      listing(7, "Shop D", None)]
    body = find(client).json()
    assert len({m["title"] for m in body["matches"]}) == 3
    top = body["matches"][0]
    assert [(s["source"], s["price"]) for s in top["shops"]] == [
        ("Shop C", "60.00"), ("Shop A", "90.00"), ("Shop B", "120.00"), ("Shop D", None)]
    assert [s["price_varies"] for s in top["shops"]] == [False, True, False, False]  # A: 90 and 150
    assert (top["source"], top["price"]) == ("Shop C", "60.00")
    assert body["found"] == 7 and body["compared"] == 3


def test_the_same_title_with_another_photo_is_another_product(client, google):
    google.results = [listing(1, "Shop A", 90), listing(2, "Shop A", 90, name="red", product_id="78")]
    assert len(find(client).json()["matches"]) == 2


def test_local_only_leaves_overseas_shops_out_of_the_list(client, google):
    google.results = [listing(1, "Shop A", 90), listing(2, "Far Shop", 50, original="US$38")]
    [match] = find(client, local_only="true").json()["matches"]
    assert [s["source"] for s in match["shops"]] == ["Shop A"]


def test_each_shop_of_a_shared_product_opens_its_own_page(client, google):
    google.results = [listing(1, "Shop A", 90), listing(2, "Shop B", 60)]
    google.stores = [{"name": "Shop A", "link": "https://a.example/lamp"},
                     {"name": "Shop B", "link": "https://b.example/lamp"}]
    find(client)

    def open_shop(source):
        return client.post("/shopping/link", data={
            "query": "globe chandelier", "country": "SG", "product_id": "77", "source": source})

    assert open_shop("Shop A").json() == {"url": "https://a.example/lamp"}
    assert open_shop("Shop B").json() == {"url": "https://b.example/lamp"}  # not A's saved link
    assert google.calls[-1]["page_token"] == "token-2"
    assert open_shop("Nobody").status_code == 404


# --- Results are checked -------------------------------------------------------------------

@pytest.mark.parametrize("bad", [
    {"thumbnail": "https://evil.example/photo.jpg"},  # photo not on Google's image servers
    {"thumbnail": "http://encrypted-tbn1.gstatic.com/x"},  # not https
    {"thumbnail": "https://gstatic.com.evil.example/x"},
    {"thumbnail": "https://www.gstatic.com/x"},  # Google, but not the shopping photo servers
    {"product_id": "../../etc"},
    {"title": ""},
    {"title": "x" * 301},
    {"source": None},
    {"extracted_price": -5},
    {"extracted_price": "lots"},
    {"immersive_product_page_token": None},
])
def test_results_that_fail_a_check_are_left_out(bad):
    products = shopping.parse_products({"shopping_results": [item("tan", 1, **bad), item("red", 2), "junk"]})
    assert [p.title for p in products] == ["red globe chandelier"]


def test_no_results_is_not_an_error(client, google):
    google.results = []
    body = find(client).json()
    assert body["matches"] == [] and body["found"] == 0


def test_a_failed_search_says_so(client, google):
    google.error = "Shopping search failed. Use the shop links."
    response = find(client)
    assert response.status_code == 502 and response.json()["detail"] == google.error


# --- Cost: cache and limits ------------------------------------------------------------------

def test_the_same_search_again_is_free(client, google):
    find(client)
    find(client, query="  Globe   CHANDELIER ")
    signed_in("bob").post("/shopping/matches", files={"image": ("s.jpg", jpeg(TAN), "image/jpeg")},
                          data={"query": "globe chandelier", "country": "SG"})
    assert len(google.calls) == 1


def test_another_country_is_another_search(client, google):
    find(client)
    find(client, country="MY")
    assert len(google.calls) == 2


def test_an_old_cached_search_is_done_again(client, google):
    find(client)
    with SessionLocal() as db:
        db.execute(update(ShoppingCache).values(created_at=shopping.now() - timedelta(hours=25)))
        db.commit()
    find(client)
    assert len(google.calls) == 2


def test_daily_limit_per_user(client, google, monkeypatch):
    monkeypatch.setattr(shopping.settings, "shopping_per_day", 2)
    assert find(client, query="vase one").status_code == 200
    assert find(client, query="vase two").status_code == 200
    response = find(client, query="vase three")
    assert response.status_code == 429 and "2 shopping searches" in response.json()["detail"]
    assert int(response.headers["Retry-After"]) > 0
    assert find(client, query="vase one").status_code == 200  # cached: still fine
    assert signed_in("bob").post("/shopping/matches", files={"image": ("s.jpg", jpeg(TAN), "image/jpeg")},
                                 data={"query": "vase three", "country": "SG"}).status_code == 200


def test_daily_limit_for_everyone(client, google, monkeypatch):
    monkeypatch.setattr(shopping.settings, "shopping_all_users_per_day", 1)
    assert find(client, query="vase one").status_code == 200
    bob = signed_in("bob").post("/shopping/matches", files={"image": ("s.jpg", jpeg(TAN), "image/jpeg")},
                                data={"query": "vase two", "country": "SG"})
    assert bob.status_code == 429


def test_a_failed_search_doesnt_count(client, google, monkeypatch):
    monkeypatch.setattr(shopping.settings, "shopping_per_day", 1)
    google.error = "Shopping search didn't answer. Try again."
    assert find(client).status_code == 502
    google.error = None
    assert find(client).status_code == 200


# --- The shop's own link ----------------------------------------------------------------------

def test_shop_link_is_the_listing_shops_own(client, google):
    find(client)
    response = link(client, "1001")
    assert response.status_code == 200
    assert response.json() == {"url": "https://lampshop.sg/products/globe"}
    assert google.calls[-1] == {"engine": "google_immersive_product", "page_token": "token-1"}


def test_shop_link_is_looked_up_once(client, google):
    find(client)
    link(client)
    link(client)
    assert len(google.calls) == 2  # the search and one link lookup


def test_shop_link_falls_back_to_the_first_https_shop(client, google):
    google.stores = [{"name": "A", "link": "javascript:alert(1)"}, {"name": "B", "link": "http://b.example/"},
                     {"name": "C", "link": "https://c.example/p"}, {"name": "D"}]
    find(client)
    assert link(client).json() == {"url": "https://c.example/p"}


def test_no_usable_shop_link(client, google):
    google.stores = [{"name": "Lamp Shop SG", "link": "data:text/html,hi"}]
    find(client)
    assert link(client).status_code == 404


def test_shop_link_only_for_results_of_a_recent_search(client, google):
    assert link(client).status_code == 404  # nothing searched yet: no token to use
    find(client)
    assert link(client, "9999").status_code == 404
    assert len(google.calls) == 1


@pytest.mark.parametrize("product_id", ["abc", "1" * 31, "1 OR 1=1"])
def test_shop_link_product_id_must_be_digits(client, google, product_id):
    assert link(client, product_id).status_code == 422


def test_shop_link_counts_towards_the_limit(client, google, monkeypatch):
    monkeypatch.setattr(shopping.settings, "shopping_per_day", 1)
    find(client)
    assert link(client).status_code == 429


# --- The SerpApi request itself ----------------------------------------------------------------

def test_without_a_key_nothing_is_sent(monkeypatch):
    monkeypatch.setattr(shopping.settings, "serpapi_key", shopping.settings.serpapi_key.__class__(""))
    sent = []
    client = httpx2.Client(transport=httpx2.MockTransport(lambda r: sent.append(r) or httpx2.Response(200, json={})))
    with pytest.raises(shopping.ShoppingError, match="isn't set up"):
        real_serpapi({"engine": "google_shopping", "q": "vase"}, client)
    assert sent == []


def test_network_errors_never_show_the_key(monkeypatch):
    monkeypatch.setattr(shopping.settings, "serpapi_key", shopping.settings.serpapi_key.__class__("sk-secret-123"))

    def fail(request):
        raise httpx2.ConnectError(f"couldn't connect to {request.url}", request=request)

    client = httpx2.Client(transport=httpx2.MockTransport(fail))
    with pytest.raises(shopping.ShoppingError) as caught:
        real_serpapi({"engine": "google_shopping", "q": "vase"}, client)
    # "from None": the original error (whose message has the URL, and so the key) isn't chained.
    assert "sk-secret-123" not in str(caught.value)
    assert caught.value.__cause__ is None and caught.value.__suppress_context__


@pytest.mark.parametrize(("status", "body", "expected"), [
    (200, {"error": "Google hasn't returned any results for this query."}, {}),
    (429, {"error": "Your account has run out of searches."}, "used up"),
    (401, {"error": "Invalid API key."}, "failed"),
    (500, {"oops": True}, "failed"),
    (200, ["not", "a", "dict"], "unexpected"),
])
def test_serpapi_answers(monkeypatch, status, body, expected):
    monkeypatch.setattr(shopping.settings, "serpapi_key", shopping.settings.serpapi_key.__class__("sk-test"))
    client = httpx2.Client(transport=httpx2.MockTransport(lambda r: httpx2.Response(status, json=body)))
    if isinstance(expected, dict):
        assert real_serpapi({"engine": "google_shopping", "q": "vase"}, client) == expected
    else:
        with pytest.raises(shopping.ShoppingError, match=expected):
            real_serpapi({"engine": "google_shopping", "q": "vase"}, client)


def test_the_key_is_sent_to_serpapi_only(monkeypatch):
    monkeypatch.setattr(shopping.settings, "serpapi_key", shopping.settings.serpapi_key.__class__("sk-test"))
    seen = []
    client = httpx2.Client(transport=httpx2.MockTransport(
        lambda r: seen.append(r.url) or httpx2.Response(200, json={"shopping_results": []})))
    real_serpapi({"engine": "google_shopping", "q": "vase"}, client)
    assert seen[0].host == "serpapi.com" and seen[0].scheme == "https"
    assert seen[0].params["api_key"] == "sk-test"
