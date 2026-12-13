"""v1 search links: ready-made shop searches for a phrase. Free, and always works."""

from enum import StrEnum
from urllib.parse import quote, urlencode


class Country(StrEnum):
    MY = "MY"
    SG = "SG"


# {q} is replaced with the URL-encoded search phrase.
SHOP_SEARCH_URLS: dict[Country, dict[str, str]] = {
    Country.MY: {
        "Shopee": "https://shopee.com.my/search?{q}",
        "Lazada": "https://www.lazada.com.my/catalog/?{q}",
        "IKEA": "https://www.ikea.com/my/en/search/?{q}",
    },
    Country.SG: {
        "Shopee": "https://shopee.sg/search?{q}",
        "Lazada": "https://www.lazada.sg/catalog/?{q}",
        "IKEA": "https://www.ikea.com/sg/en/search/?{q}",
    },
}
QUERY_PARAM = {"Shopee": "keyword", "Lazada": "q", "IKEA": "q"}


def build_search_links(phrase: str, country: Country) -> list[dict[str, str]]:
    links = []
    for shop, template in SHOP_SEARCH_URLS[country].items():
        query = urlencode({QUERY_PARAM[shop]: phrase}, quote_via=quote)
        links.append({"shop": shop, "url": template.format(q=query)})
    return links
