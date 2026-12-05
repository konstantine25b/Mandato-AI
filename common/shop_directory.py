"""The test merchants. All are invented; none is a real company.

``tier`` is Mandato AI's own opinion of a merchant. The rest is what the shop itself
publishes: what it sells and its delivery and return terms.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from pathlib import Path


@dataclass(frozen=True)
class ShopInfo:
    id: str
    name: str
    tagline: str
    tier: str  # trusted | standard | low
    categories: tuple[str, ...]
    delivery_days: int
    delivery_fee_gel: float
    free_delivery_over_gel: float
    return_days: int
    currency: str = "GEL"  # what the shop prices and signs in; fees above are in this currency
    accepts: tuple[str, ...] = ("card",)  # "card" (TBC rails) and/or "usdc" (Solana devnet, test funds)
    solana_address: str = ""  # devnet address that receives USDC; filled from .env.solana by the setup script


_SHOPS = (
    ShopInfo("techshop", "ტექნოლაინი", "ტექნიკა და აქსესუარები", "trusted",
             ("electronics", "accessories", "home"), 2, 5, 100, 14),
    ShopInfo("gadgethub", "გაჯეტ ჰაბი", "გაჯეტები და სათამაშოები", "standard",
             ("electronics", "accessories", "home", "toys"), 3, 6, 100, 14),
    ShopInfo("zoomstore", "ბაზარი 24", "მარკეტპლეისი, სხვადასხვა გამყიდველი", "low",
             ("electronics", "accessories", "home", "books", "toys", "beauty", "grocery", "gift_cards", "sports",
              "clothing", "stationery", "pets", "baby"), 4, 8, 100, 7),
    ShopInfo("bookhouse", "წიგნის სახლი", "წიგნები, საკანცელარიო, სამაგიდო თამაშები", "trusted",
             ("books", "stationery", "toys", "gift_cards"), 2, 4, 50, 14),
    ShopInfo("homeplus", "სახლი პლუს", "სახლი, მოვლა, სურსათი და შინაური ცხოველები", "standard",
             ("home", "beauty", "grocery", "pets"), 2, 6, 120, 14),
    ShopInfo("sportline", "სპორტ ხაზი", "სპორტი და ტანსაცმელი", "standard",
             ("sports", "clothing", "accessories"), 3, 7, 150, 30),
    ShopInfo("kidsworld", "ბავშვების სამყარო", "სათამაშოები და ბავშვის ნივთები", "standard",
             ("toys", "baby", "books"), 3, 5, 80, 14),
    ShopInfo("globalbox", "გლობალ ბოქსი", "საერთაშორისო მაღაზია, ფასები დოლარში", "standard",
             ("electronics", "accessories", "toys"), 9, 6, 60, 14, "USD"),
    # Digital goods paid in USDC on Solana devnet (x402). Prices are tiny: the test faucet is limited.
    ShopInfo("digishelf", "ციფრული თარო", "ელექტრონული და აუდიოწიგნები, მყისიერი ჩამოტვირთვა", "standard",
             ("digital",), 0, 0, 0, 14, "USD", ("usdc",)),
    ShopInfo("appkeys", "აპ-გასაღები", "პროგრამების ლიცენზიები და თამაშის კოდები", "standard",
             ("digital",), 0, 0, 0, 14, "USD", ("usdc",)),
    ShopInfo("priceradar", "ფასების რადარი", "ფასების შედარების API, აგენტი იხდის ყოველ მოთხოვნაზე", "trusted",
             ("digital",), 0, 0, 0, 0, "USD", ("usdc",)),
    ShopInfo("cryptodeals", "კრიპტო დილსი", "იაფი ციფრული შეთავაზებები, ახალი და უცნობი გამყიდველი", "low",
             ("digital",), 0, 0, 0, 3, "USD", ("usdc",)),
)

SOLANA_ENV = Path(__file__).resolve().parent.parent / ".env.solana"


def solana_addresses(path: Path = SOLANA_ENV) -> dict[str, str]:
    """NAME=address lines written by scripts/solana_setup.py. Public addresses only."""
    if not path.exists():
        return {}
    pairs = (line.split("=", 1) for line in path.read_text().splitlines() if "=" in line and not line.startswith("#"))
    return {name.strip(): value.strip() for name, value in pairs}


_ADDRESSES = solana_addresses()
SHOPS: dict[str, ShopInfo] = {
    s.id: replace(s, solana_address=_ADDRESSES.get(f"SOLANA_ADDRESS_{s.id.upper()}", "")) for s in _SHOPS}
USDC_SHOPS = tuple(s.id for s in _SHOPS if "usdc" in s.accepts)


def usdc_only(shop_id: str) -> bool:
    return shop_id in SHOPS and SHOPS[shop_id].accepts == ("usdc",)


def delivery_fee_minor(shop_id: str, subtotal_minor: int) -> int:
    info = SHOPS[shop_id]
    return 0 if subtotal_minor >= info.free_delivery_over_gel * 100 else int(round(info.delivery_fee_gel * 100))


def shops_selling(categories: list[str]) -> list[str]:
    return [s.id for s in _SHOPS if set(s.categories) & set(categories)]


# How people write each name: Georgian stems (endings are allowed after them) and Latin spellings.
ALIASES: dict[str, tuple[str, ...]] = {
    "techshop": ("ტექნოლაინ", "ტექნო ლაინ", "ტექნოლანდ", "ტექნო ლანდ", "ტექნოლენდ", "ტექნო ლენდ", "technoland",
                 "techno land", "technoline", "techno line", "technolain", "teqnoland", "teknoland", "teqnolain",
                 "teknolain", "teqnolaini", "techshop", "tech shop"),
    "gadgethub": ("გაჯეტ ჰაბ", "გაჯეთ ჰაბ", "gadget hub", "gadgethub", "gajet hab", "gadjet hab", "gajet hub"),
    "zoomstore": ("ბაზარი 24", "ბაზარ 24", "bazari 24", "bazar 24", "zoomstore", "zoom store"),
    "bookhouse": ("წიგნის სახლ", "bookhouse", "book house", "wignis saxl", "wignis sahl", "tsignis sakhl", "cignis saxl"),
    "homeplus": ("სახლი პლუს", "სახლ პლუს", "homeplus", "home plus", "saxli plus", "sahli plus", "sakhli plus"),
    "sportline": ("სპორტ ხაზ", "sportline", "sport line", "sport xaz", "sport khaz", "sport haz"),
    "kidsworld": ("ბავშვების სამყარ", "kidsworld", "kids world", "bavshvebis samyar"),
    "globalbox": ("გლობალ ბოქს", "გლობალბოქს", "globalbox", "global box", "global boks"),
    "digishelf": ("ციფრული თარო", "ციფრულ თარო", "digishelf", "digi shelf", "cifruli taro"),
    "appkeys": ("აპ-გასაღებ", "აპ გასაღებ", "appkeys", "app keys", "ap gasageb"),
    "priceradar": ("ფასების რადარ", "priceradar", "price radar", "fasebis radar"),
    "cryptodeals": ("კრიპტო დილს", "cryptodeals", "crypto deals", "kripto dils"),
}
_ENDING = r"(?:[-–']?(?:[ა-ჰ]+|[a-z]+))?"
_NEGATED_AFTER = re.compile(r"\s*,?\s*(?:გარდა|გარეშე|garda\b|gareshe\b|არ (?:მინდა|იყიდო|გინდა)|ar (?:minda|iyido)\b)")
_NEGATED_BEFORE = re.compile(
    r"(?:გარდა|(?<![ა-ჰ])არა|(?<![a-z])(?:garda|ara|except(?: for| from)?|excluding|besides|without|not(?: from)?))\s*:?\s*$")
_JOINER = re.compile(r"\s*(?:,|და|ან|da|an|and|or|&)?\s*")


def _pattern(alias: str) -> str:
    body = r"[\s\-–]*".join(re.escape(word) for word in alias.split())
    return (r"(?<![a-z])" if alias[0].isascii() else "") + body + _ENDING


_NAMES = [(shop, re.compile(_pattern(alias))) for shop, aliases in ALIASES.items() for alias in aliases]


def shop_mentions(text: str) -> list[tuple[int, int, str]]:
    """(start, end, shop id) for every shop named in the text, endings included."""
    lowered = text.lower()
    found = sorted(((m.start(), m.end(), shop) for shop, rx in _NAMES for m in rx.finditer(lowered)),
                   key=lambda f: (f[0], -f[1]))
    out: list[tuple[int, int, str]] = []
    for item in found:
        if not out or item[0] >= out[-1][1]:
            out.append(item)
    return out


def without_shop_names(text: str) -> str:
    """So that "წიგნის სახლი" is not read as wanting a book, nor "technoland" as wanting tech."""
    for start, end, _ in reversed(shop_mentions(text)):
        text = f"{text[:start]} {text[end:]}"
    return text


def shop_rules(text: str) -> tuple[list[str], list[str]]:
    """(only these shops, never these shops) as the sentence says. Naming a shop means "from there"."""
    lowered = text.lower()
    groups: list[list[tuple[int, int, str]]] = []
    for item in shop_mentions(text):  # "X and Y except" negates both
        if groups and _JOINER.fullmatch(lowered[groups[-1][-1][1]:item[0]]):
            groups[-1].append(item)
        else:
            groups.append([item])
    only: list[str] = []
    excluded: list[str] = []
    used = 0  # a "გარდა" that closed one name cannot also open the next
    for group in groups:
        before = _NEGATED_BEFORE.search(lowered[:group[0][0]])
        negated = before is not None and before.start() >= used
        for _, end, _shop in group:
            if after := _NEGATED_AFTER.match(lowered[end:]):
                negated, used = True, end + after.end()
        (excluded if negated else only).extend(shop for _, _, shop in group)
    excluded = list(dict.fromkeys(excluded))
    return [s for s in dict.fromkeys(only) if s not in excluded], excluded


# Shops people may name that are not connected here. Listed only so the request can be answered honestly.
# "Amazon" is also a brand, so a name counts only when the sentence takes it as a source.
_ELSEWHERE = {
    "ამაზონი": ("ამაზონ", "amazon"), "ალტა": ("ალტა", "alta"), "ზუმერი": ("ზუმერ", "zoommer", "zumer"),
    "ალიექსპრესი": ("ალიექსპრეს", "aliexpress"), "ტემუ": ("ტემუ", "temu"), "eBay": ("იბეი", "ebay"),
}
_ONLY_FROM = (
    re.compile(r"(?:მხოლოდ|მარტო)\s+((?:[^\s,.;!?]+\s+){0,2}?[^\s,.;!?]*?)-?დან(?![ა-ჰ])"),
    re.compile(r"(?<![ა-ჰ])([^\s,.;!?]+?)-?დან\s+(?:მხოლოდ|მარტო)(?![ა-ჰ])"),
    re.compile(r"(?<![a-z])(?:mxolod|mholod|mkholod|marto)\s+((?:[a-z0-9]+\s+)?[a-z0-9]+?)-?i?dan(?![a-z])", re.I),
    re.compile(r"\b(?:only|just)\s+(?:from|at|on)\s+(?:the\s+)?([\w&'.-]*\w(?:\s+(?-i:[A-Z])[\w&'.-]*\w)?)", re.I),
    re.compile(r"\bfrom\s+((?-i:[A-Z])[\w&'.-]*\w)\s+only\b", re.I),
)
# words that can stand in those places without naming a shop
_NOT_A_SHOP = ("სანდო", "მაღაზი", "ლარ", "ხვალ", "დღე", "კვირ", "თვე", "თბილის", "საქართველ", "sando", "magazi",
               "maghazi", "lari", "xval", "trusted", "reliable", "shop", "store", "local", "georgia", "tbilisi")


def _as_written(word: str, georgian_i: bool) -> str:
    word = word.strip(" -–'„“\"")
    if re.fullmatch(r"[ა-ჰ ]+", word):
        if georgian_i and word.endswith("ი"):
            return word
        return word if word[-1] in "აეიოუ" else word + "ი"
    return word[:1].upper() + word[1:]


def unknown_shops(text: str) -> list[str]:
    """Shops the person wants to buy from that are not among ours."""
    rest = without_shop_names(text)
    found: dict[str, str] = {}
    for name, stems in _ELSEWHERE.items():
        for stem in stems:
            latin = stem.isascii()
            source = (rf"(?<![a-z]){stem}(?:-?i?dan(?![a-z])|-დან|იდან|დან)|\b(?:from|at)\s+{stem}\b" if latin
                      else rf"{stem}ი?-?დან(?![ა-ჰ])")
            if re.search(source, rest, re.I):
                found[name.lower()] = name
    for rx in _ONLY_FROM:
        for match in rx.finditer(rest):
            raw = re.sub(r"^(?:(?:ან|და|an|da|or|and)\s+)+", "", match.group(1).strip())
            lowered = raw.lower()
            if not raw or any(ch.isdigit() for ch in raw) or any(w in lowered for w in _NOT_A_SHOP):
                continue
            if any(stem in lowered for stems in _ELSEWHERE.values() for stem in stems):
                continue  # already counted under its usual name
            shown = _as_written(raw, georgian_i=True)
            found.setdefault(shown.lower(), shown)
    return list(found.values())


PLACEHOLDER_BRANDS = frozenset({"NoLabel", "PriceRadar"})


def product_name(brand: str, model: str) -> str:
    """What a product is called on a screen. A "brand" that is only the shop's own name (shown beside it anyway)
    or a placeholder is left out."""
    shop_names = {info.name for info in SHOPS.values()}
    return model if brand in shop_names or brand in PLACEHOLDER_BRANDS else f"{brand} {model}"
