"""Excel export: items grouped by product type, with subtotals and totals per currency.

Totals are values, not formulas: the file is a snapshot of what's in Nookmark.
Prices in different currencies are never added together.
"""

from collections import defaultdict
from collections.abc import Iterable
from decimal import Decimal
from io import BytesIO

from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Font, PatternFill
from openpyxl.worksheet.worksheet import Worksheet

from app.enums import ProductType
from app.models import Item

COLUMNS = [  # (header, width)
    ("Type", 12), ("Item", 36), ("Brand", 16), ("Colour", 14), ("Material", 14),
    ("Price", 11), ("Currency", 9), ("Shop", 10), ("Source", 10), ("Added", 12),
]
PRICE_COL = 6
MONEY = "#,##0.00"
BOLD = Font(bold=True)
GROUP_FILL = PatternFill("solid", fgColor="EDE8E1")
NOT_SORTED = "Not sorted"


def build_workbook(items: Iterable[Item]) -> bytes:
    groups: dict[str, list[Item]] = defaultdict(list)
    for item in items:
        groups[item.product_type or NOT_SORTED].append(item)
    order = [t.value for t in ProductType if t.value in groups]
    if NOT_SORTED in groups:
        order.append(NOT_SORTED)

    wb = Workbook()
    sheet = wb.active
    sheet.title = "Items"
    totals: dict[tuple[str, str], list[Decimal]] = defaultdict(list)  # (type, currency) → prices
    unpriced: dict[str, int] = defaultdict(int)

    for col, (header, width) in enumerate(COLUMNS, start=1):
        put(sheet, 1, col, header).font = BOLD
        sheet.column_dimensions[sheet.cell(1, col).column_letter].width = width
    sheet.freeze_panes = "A2"
    row = 2

    for type_name in order:
        group = sorted(groups[type_name], key=lambda i: (name_of(i).lower(), i.id))
        for col in range(1, len(COLUMNS) + 1):
            sheet.cell(row, col).fill = GROUP_FILL
        put(sheet, row, 1, f"{type_name.capitalize()} ({len(group)})").font = BOLD
        row += 1

        for item in group:
            put(sheet, row, 1, type_name)
            put(sheet, row, 2, name_of(item))
            put(sheet, row, 3, item.brand)
            put(sheet, row, 4, item.colour)
            put(sheet, row, 5, item.material)
            if item.price is not None and item.currency:
                sheet.cell(row, PRICE_COL, item.price).number_format = MONEY
                put(sheet, row, 7, item.currency)
                totals[(type_name, item.currency)].append(item.price)
            else:
                unpriced[type_name] += 1
            link(sheet, row, 8, item.shop_url, "Open shop", https_only=True)
            link(sheet, row, 9, item.url, "Open", https_only=False)
            if item.created_at:
                sheet.cell(row, 10, item.created_at.date()).number_format = "yyyy-mm-dd"
            row += 1

        # One subtotal line per currency in this group.
        for (t, currency), prices in sorted(totals.items()):
            if t == type_name:
                put(sheet, row, 2, f"Subtotal {currency}").font = BOLD
                cell = sheet.cell(row, PRICE_COL, sum(prices))
                cell.number_format, cell.font = MONEY, BOLD
                put(sheet, row, 7, currency)
                row += 1
        row += 1  # blank line between groups

    write_totals(wb.create_sheet("Totals"), order, totals, unpriced)
    out = BytesIO()
    wb.save(out)
    return out.getvalue()


def write_totals(sheet: Worksheet, order: list[str],
                 totals: dict[tuple[str, str], list[Decimal]], unpriced: dict[str, int]) -> None:
    for col, (header, width) in enumerate(
        [("Type", 14), ("Currency", 10), ("Priced items", 13), ("Total", 13), ("No price yet", 13)],
        start=1,
    ):
        put(sheet, 1, col, header).font = BOLD
        sheet.column_dimensions[sheet.cell(1, col).column_letter].width = width
    row = 2
    for type_name in order:
        currencies = sorted(c for t, c in totals if t == type_name) or [None]
        for currency in currencies:
            prices = totals.get((type_name, currency), []) if currency else []
            put(sheet, row, 1, type_name)
            put(sheet, row, 2, currency)
            sheet.cell(row, 3, len(prices))
            if currency:
                sheet.cell(row, 4, sum(prices)).number_format = MONEY
            if currency == currencies[0]:
                sheet.cell(row, 5, unpriced.get(type_name, 0))
            row += 1

    row += 1
    grand: dict[str, list[Decimal]] = defaultdict(list)
    for (_, currency), prices in totals.items():
        grand[currency].extend(prices)
    for currency in sorted(grand):
        put(sheet, row, 1, "All").font = BOLD
        put(sheet, row, 2, currency).font = BOLD
        sheet.cell(row, 3, len(grand[currency])).font = BOLD
        cell = sheet.cell(row, 4, sum(grand[currency]))
        cell.number_format, cell.font = MONEY, BOLD
        row += 1
    if not grand:
        put(sheet, row, 1, "No prices yet")


def name_of(item: Item) -> str:
    return item.item_name or item.title or "Untitled item"


def put(sheet: Worksheet, row: int, col: int, value: str | None):
    """Write text as text, never as a formula.

    Item names, brands and titles come from users, the vision model and web pages.
    openpyxl turns any string starting with "=" into a formula, so "=HYPERLINK(...)"
    in an item name would become a live formula in the user's Excel. Forcing the
    cell type to string stops that. Characters Excel can't store are removed.
    """
    cell = sheet.cell(row, col)
    if value is not None:
        cell.value = ILLEGAL_CHARACTERS_RE.sub("", str(value))
        cell.data_type = "s"
    return cell


def link(sheet: Worksheet, row: int, col: int, url: str | None, label: str, https_only: bool) -> None:
    allowed = ("https://",) if https_only else ("https://", "http://")
    if url and url.startswith(allowed):
        cell = put(sheet, row, col, label)
        cell.hyperlink = url
        cell.style = "Hyperlink"
