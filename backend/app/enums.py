"""Fixed lists shared by the database, the API and the vision model."""

from enum import StrEnum


class ProductType(StrEnum):
    seating = "seating"
    table = "table"
    bed = "bed"
    storage = "storage"
    lighting = "lighting"
    rug = "rug"
    textiles = "textiles"
    decor = "decor"
    plant = "plant"
    kitchen = "kitchen"
    bathroom = "bathroom"
    outdoor = "outdoor"
    other = "other"


class Country(StrEnum):
    MY = "MY"
    SG = "SG"


CURRENCY = {Country.MY: "MYR", Country.SG: "SGD"}
