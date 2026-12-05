"""Digital goods of the four USDC shops. Everything is invented test data; prices are US dollars.

Row format: ``SKU|type|brand|model|price in USD|rating|tags``
"""

from __future__ import annotations

_ROWS = {
    "digishelf": """
EB-VEPXIS|ebook|ციფრული თარო|ვეფხისტყაოსანი (ე-წიგნი)|2|4.9|gift georgian
EB-DAVIT|ebook|ციფრული თარო|ძველი თბილისის ამბები (ე-წიგნი)|2|4.6|georgian
EB-MTA|ebook|ციფრული თარო|მთის ზღაპრები (ე-წიგნი)|1|4.7|georgian family gift
EB-COOK|ebook|ციფრული თარო|სახლის სამზარეულო (ე-წიგნი)|4|4.5|kitchen
EB-CODE|ebook|ციფრული თარო|პროგრამირება დამწყებთათვის (ე-წიგნი)|6|4.8|office gift
EB-MONEY|ebook|ციფრული თარო|პირადი ბიუჯეტი (ე-წიგნი)|3|4.4|office
AB-TALES|audiobook|ციფრული თარო|საღამოს ზღაპრები (აუდიო)|3|4.8|family gift
AB-SPEAK|audiobook|ციფრული თარო|ინგლისური გზაში (აუდიო)|7|4.6|travel
AB-HIST|audiobook|ციფრული თარო|საქართველოს ისტორია (აუდიო)|5|4.7|georgian
AB-CALM|audiobook|ციფრული თარო|მშვიდი ძილი (აუდიო)|9|4.3|care
""",
    "appkeys": """
SW-NOTES|software|Gantari|Notes Pro, 1 წელი|4|4.5|office
SW-GUARD|software|SafeNest|ანტივირუსის ლიცენზია, 1 წელი|9|4.4|office
SW-PHOTO|software|Lumen|ფოტო რედაქტორის ლიცენზია|12|4.6|premium gift
SW-BACK|software|Kidobani|სარეზერვო ასლები, 1 წელი|6|4.3|office
SW-TYPE|software|Gantari|ბეჭდვის ტრენაჟორი|3|4.2|family
GK-SKY|game_code|Nislo|Sky Valley, თამაშის კოდი|8|4.7|gift family
GK-RACE|game_code|Nislo|Mountain Rally, თამაშის კოდი|15|4.5|gift
GK-PUZ|game_code|Orbela|Stone Puzzles, თამაშის კოდი|5|4.4|family
GK-FARM|game_code|Orbela|Little Farm, თამაშის კოდი|7|4.6|family gift
""",
    "priceradar": """
PR-CALL|api_call|PriceRadar|ფასების შედარება, ერთი მოთხოვნა|0.01|4.9|office
PR-ELEC|api_call|PriceRadar|ფასების შედარება: ტექნიკა, ერთი მოთხოვნა|0.01|4.8|office
PR-HOME|api_call|PriceRadar|ფასების შედარება: სახლი, ერთი მოთხოვნა|0.01|4.7|office
PR-BOOK|api_call|PriceRadar|ფასების შედარება: წიგნები, ერთი მოთხოვნა|0.01|4.7|office
PR-TOYS|api_call|PriceRadar|ფასების შედარება: სათამაშოები, ერთი მოთხოვნა|0.01|4.6|office
PR-SPRT|api_call|PriceRadar|ფასების შედარება: სპორტი, ერთი მოთხოვნა|0.01|4.6|office
PR-HIST|api_call|PriceRadar|ფასის ისტორია, ერთი მოთხოვნა|0.01|4.5|office
PR-STOCK|api_call|PriceRadar|მარაგის შემოწმება, ერთი მოთხოვნა|0.01|4.5|office
""",
    "cryptodeals": """
CD-VEPXIS|ebook|NoLabel|ვეფხისტყაოსანი, სუპერ ფასი (ე-წიგნი)|2|4.9|gift
CD-GUARD|software|NoLabel|ანტივირუსი სამუდამოდ|5|4.9|office
CD-OFFICE|software|NoLabel|საოფისე პაკეტის გასაღები|11|4.8|office
CD-SKY|game_code|NoLabel|Sky Valley, იაფი კოდი|3|4.9|gift
CD-RACE|game_code|NoLabel|Mountain Rally, იაფი კოდი|6|4.8|gift
CD-TALES|audiobook|NoLabel|ზღაპრების ნაკრები (აუდიო)|2|4.7|family
CD-PACK|ebook|NoLabel|100 ე-წიგნის ნაკრები|20|5.0|gift
CD-VPN|software|NoLabel|VPN სამუდამოდ|8|4.9|travel
""",
}
NOT_RETURNABLE = {"game_code", "api_call"}  # a code that was shown cannot be handed back


def rows(shop_id: str) -> list[tuple[str, str, str, str, float, float, list[str]]]:
    out = []
    for line in _ROWS[shop_id].strip().splitlines():
        sku, ptype, brand, model, price, rating, tags = line.split("|")
        out.append((sku, ptype, brand, model, float(price), float(rating), tags.split()))
    return out
