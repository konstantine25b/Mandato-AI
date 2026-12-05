"""The closed vocabulary of product categories and types.

Shops, the compiler, hard limits and the auditor all use these identifiers, so a
merchant cannot invent a category that slips past a mandate.
"""

from __future__ import annotations

import re

from .shop_directory import without_shop_names

# product_type -> (category, English label, Georgian label, keyword stems in ka / translit / en)
PRODUCT_TYPES: dict[str, tuple[str, str, str, tuple[str, ...]]] = {
    "headphones": ("electronics", "headphones", "ყურსასმენი", ("ყურსასმენ", "ნაუშნიკ", "yursasmen", "headphone", "earbud", "airpods")),
    "speaker": ("electronics", "speaker", "დინამიკი", ("დინამიკ", "კოლონკ", "dinamik", "kolonk", "speaker")),
    "smartwatch": ("electronics", "smartwatch", "სმარტ საათი", ("სმარტ საათ", "სმარტსაათ", "ჭკვიანი საათ", "smartwatch", "smart watch", "smart saat")),
    "fitness_band": ("electronics", "fitness band", "ფიტნეს სამაჯური", ("ფიტნეს", "სამაჯურ", "fitness", "smart band")),
    "e_reader": ("electronics", "e-reader", "ე-რიდერი", ("ელექტრონული წიგნ", "ე-რიდერ", "kindle", "e-reader", "ereader")),
    "tablet": ("electronics", "tablet", "პლანშეტი", ("პლანშეტ", "planshet", "tablet", "ipad")),
    "smartphone": ("electronics", "smartphone", "სმარტფონი", ("სმარტფონ", "ტელეფონ", "smartphone", "telefon", "iphone")),
    "camera": ("electronics", "camera", "კამერა", ("კამერა", "ფოტოაპარატ", "camera", "kamera")),
    "powerbank": ("accessories", "power bank", "პაუერბანკი", ("პაუერბანკ", "powerbank", "power bank", "დამტენი ბანკ")),
    "charger": ("accessories", "charger", "დამტენი", ("დამტენ", "charger", "damten")),
    "phone_case": ("accessories", "phone or earbud case", "ქეისი", ("ქეის", "ჩასადებ", "case", "keisi")),
    "cable": ("accessories", "cable", "კაბელი", ("კაბელ", "cable", "kabel")),
    "backpack": ("accessories", "backpack", "ზურგჩანთა", ("ზურგჩანთ", "ჩანთა", "backpack", "chanta")),
    "mouse": ("accessories", "mouse", "მაუსი", ("მაუს", "mouse", "mausi")),
    "keyboard": ("accessories", "keyboard", "კლავიატურა", ("კლავიატურ", "keyboard", "klaviatur")),
    "kettle": ("home", "kettle", "ჩაიდანი", ("ჩაიდან", "kettle", "chaidan")),
    "coffee_maker": ("home", "coffee maker", "ყავის აპარატი", ("ყავის", "coffee", "yavis")),
    "desk_lamp": ("home", "desk lamp", "მაგიდის ნათურა", ("ნათურ", "ლამფ", "lamp", "natura")),
    "blender": ("home", "blender", "ბლენდერი", ("ბლენდერ", "blender")),
    "book": ("books", "book", "წიგნი", ("წიგნ", "book", "wigni", "tsigni")),
    "board_game": ("toys", "board game", "სამაგიდო თამაში", ("სამაგიდო", "თამაშ", "board game", "tamashi")),
    "construction_set": ("toys", "construction set", "კონსტრუქტორი", ("კონსტრუქტორ", "ლეგო", "lego", "konstruqtor")),
    "perfume": ("beauty", "perfume", "სუნამო", ("სუნამო", "პარფიუმ", "perfume", "sunamo")),
    "hair_dryer": ("beauty", "hair dryer", "ფენი", ("ფენი", "hair dryer", "feni")),
    "gift_card": ("gift_cards", "gift card", "სასაჩუქრე ბარათი", ("სასაჩუქრე ბარათ", "gift card", "voucher", "ვაუჩერ")),
    "coffee_beans": ("grocery", "coffee beans", "ყავის მარცვალი", ("მარცვალ", "beans", "marcval")),
    "game_console": ("electronics", "game console", "სათამაშო კონსოლი", ("კონსოლ", "console", "playstation", "nintendo", "konsol")),
    "wrist_watch": ("accessories", "wrist watch", "მაჯის საათი", ("მაჯის საათ", "wrist watch", "majis saat")),
    "wallet": ("accessories", "wallet", "საფულე", ("საფულე", "wallet", "sapule")),
    "sunglasses": ("accessories", "sunglasses", "მზის სათვალე", ("სათვალე", "sunglasses", "satvale")),
    "vacuum_cleaner": ("home", "vacuum cleaner", "მტვერსასრუტი", ("მტვერსასრუტ", "vacuum", "mtversasrut")),
    "air_fryer": ("home", "air fryer", "აეროგრილი", ("აეროგრილ", "air fryer", "aerogril")),
    "rc_car": ("toys", "remote-control car", "რადიომართვადი მანქანა", ("რადიომართვად", "სათამაშო მანქან", "rc car", "remote control car")),
    "drone": ("toys", "drone", "დრონი", ("დრონ", "drone", "droni")),
    "toy_plane": ("toys", "toy airplane", "სათამაშო თვითმფრინავი", ("თვითმფრინავ", "airplane", "aeroplane", "toy plane", "tvitmfrinav", "tvitmprinav")),
    "puzzle": ("toys", "puzzle", "ფაზლი", ("ფაზლ", "პაზლ", "puzzle", "pazl")),
    "plush_toy": ("toys", "plush toy", "რბილი სათამაშო", ("რბილი სათამაშო", "დათუნია", "plush", "teddy", "datunia")),
    "electric_shaver": ("beauty", "electric shaver", "საპარსი", ("საპარს", "shaver", "razor", "sapars")),
    "cosmetics_set": ("beauty", "cosmetics set", "კოსმეტიკის ნაკრები", ("კოსმეტიკის ნაკრებ", "cosmetic set", "cosmetics set")),
    "ball": ("sports", "ball", "ბურთი", ("ბურთ", "football", "basketball", "burti")),
    "yoga_mat": ("sports", "yoga mat", "იოგას ხალიჩა", ("იოგა", "yoga", "ioga")),
    "water_bottle": ("sports", "water bottle", "წყლის ბოთლი", ("ბოთლ", "water bottle", "botl")),
    "dumbbells": ("sports", "dumbbells", "ჰანტელები", ("ჰანტელ", "dumbbell", "hantel")),
    "chocolate_box": ("grocery", "chocolate box", "შოკოლადის ნაკრები", ("შოკოლად", "chocolate", "shokolad")),
    "tea": ("grocery", "tea", "ჩაი", ("ჩაის ", "ჩაი ", "tea set", "tea box", "chai ")),
    "laptop": ("electronics", "laptop", "ლეპტოპი", ("ლეპტოპ", "ნოუთბუქ", "laptop", "leptop", "macbook")),
    "monitor": ("electronics", "monitor", "მონიტორი", ("მონიტორ", "monitor")),
    "router": ("electronics", "router", "როუტერი", ("როუტერ", "router", "routeri", "wi-fi")),
    "external_drive": ("electronics", "external drive", "გარე მყარი დისკი", ("მყარი დისკ", "ssd", "external drive", "hard drive")),
    "microphone": ("electronics", "microphone", "მიკროფონი", ("მიკროფონ", "microphone", "mikrofon")),
    "webcam": ("electronics", "webcam", "ვებკამერა", ("ვებკამერ", "webcam")),
    "umbrella": ("accessories", "umbrella", "ქოლგა", ("ქოლგ", "umbrella", "qolga")),
    "iron": ("home", "iron", "უთო", ("უთო", "steam iron", "uto ")),
    "microwave": ("home", "microwave", "მიკროტალღური", ("მიკროტალღ", "microwave")),
    "cookware": ("home", "cookware", "ქვაბები და ტაფები", ("ქვაბ", "ტაფა", "ტაფებ", "cookware", "pan set")),
    "bedding": ("home", "bedding", "თეთრეული", ("თეთრეულ", "bedding", "tetreul")),
    "towels": ("home", "towels", "პირსახოცები", ("პირსახოც", "towel")),
    "doll": ("toys", "doll", "თოჯინა", ("თოჯინ", "doll", "tojina", "barbie")),
    "electric_toothbrush": ("beauty", "electric toothbrush", "ელექტრო კბილის ჯაგრისი", ("ჯაგრის", "toothbrush")),
    "bicycle": ("sports", "bicycle", "ველოსიპედი", ("ველოსიპედ", "ველიკ", "bicycle", "bike", "velosiped")),
    "scooter": ("sports", "scooter", "სამოკატი", ("სამოკატ", "სკუტერ", "scooter", "samokat")),
    "tent": ("sports", "tent", "კარავი", ("კარავ", "tent ", "karavi")),
    "racket": ("sports", "racket", "ჩოგანი", ("ჩოგან", "racket", "chogan")),
    "sneakers": ("clothing", "sneakers", "სპორტული ფეხსაცმელი", ("ფეხსაცმელ", "ბოტას", "კედ", "sneaker", "shoes", "botas")),
    "t_shirt": ("clothing", "t-shirt", "მაისური", ("მაისურ", "t-shirt", "tshirt", "maisur")),
    "hoodie": ("clothing", "hoodie", "ჰუდი", ("ჰუდი", "სვიტერ", "hoodie", "hudi")),
    "jacket": ("clothing", "jacket", "ქურთუკი", ("ქურთუკ", "ქურთ", "jacket", "qurtuk")),
    "socks": ("clothing", "socks", "წინდები", ("წინდ", "socks", "windebi")),
    "notebook": ("stationery", "notebook", "ბლოკნოტი", ("ბლოკნოტ", "რვეულ", "notebook", "bloknot")),
    "pen": ("stationery", "pen", "კალამი", ("კალამ", "kalami", "fountain pen", "ballpoint")),
    "art_set": ("stationery", "art set", "სახატავი ნაკრები", ("სახატავ", "ფერადი ფანქრ", "art set", "pencils")),
    "pet_food": ("pets", "pet food", "ცხოველის საკვები", ("საკვები კატ", "საკვები ძაღლ", "კატის საკვებ", "ძაღლის საკვებ", "pet food", "cat food", "dog food")),
    "pet_accessory": ("pets", "pet accessory", "ცხოველის აქსესუარი", ("საბელ", "ძაღლის საწოლ", "კატის საწოლ", "leash", "pet bed")),
    "stroller": ("baby", "stroller", "ბავშვის ეტლი", ("ეტლი", "stroller")),
    "car_seat": ("baby", "car seat", "ბავშვის ავტოსავარძელი", ("ავტოსავარძელ", "car seat")),
    "ebook": ("digital", "e-book", "ციფრული წიგნი", ("ციფრული წიგნ", "ციფრულ წიგნ", "ე-წიგნ", "ebook", "e-book", "digital book", "cifruli wign")),
    "audiobook": ("digital", "audiobook", "აუდიოწიგნი", ("აუდიოწიგნ", "აუდიო წიგნ", "audiobook", "audio book", "audiowign")),
    "software": ("digital", "software licence", "პროგრამის ლიცენზია", ("ლიცენზი", "ანტივირუს", "software", "licence", "license", "licenzia", "antivirus")),
    "game_code": ("digital", "game code", "თამაშის კოდი", ("თამაშის კოდ", "თამაშის გასაღებ", "game code", "game key", "tamashis kod")),
    "api_call": ("digital", "price API call", "ფასების შედარების მოთხოვნა", ("ფასების შედარებ", "price api")),
    "baby_care": ("baby", "baby care", "ჩვილის მოვლის ნივთი", ("ჩვილ", "საწოვარ", "ძიძა", "baby monitor", "baby bottle")),
}

CATEGORIES: dict[str, tuple[str, tuple[str, ...]]] = {
    "electronics": ("ელექტრონიკა", ("ტექნიკ", "ელექტრონიკ", "გაჯეტ", "tech", "teqnik", "teknik", "electronic", "gadget")),
    "accessories": ("აქსესუარები", ("აქსესუარ", "aqsesuar", "accessor")),
    "home": ("სახლი", ("სახლისთვის", "სამზარეულო", "home", "kitchen")),
    "books": ("წიგნები", ("წიგნ", "book")),
    "toys": ("სათამაშოები", ("სათამაშ", "satamash", "toy", "game")),
    "beauty": ("სილამაზე", ("სილამაზ", "კოსმეტიკ", "beauty", "cosmetic")),
    "grocery": ("სურსათი", ("სურსათ", "grocery")),
    "gift_cards": ("სასაჩუქრე ბარათები", ("სასაჩუქრე ბარათ", "gift card", "ვაუჩერ")),
    "sports": ("სპორტი", ("სპორტული ინვენტარ", "სავარჯიშო", "ვარჯიშ", "ფიტნეს ინვენტარ", "sports gear", "workout", "gym")),
    "clothing": ("ტანსაცმელი", ("ტანსაცმელ", "ჩასაცმელ", "clothing", "clothes", "tansacmel")),
    "stationery": ("საკანცელარიო", ("საკანცელარ", "საკანც", "stationery")),
    "pets": ("შინაური ცხოველები", ("კატისთვის", "ძაღლისთვის", "შინაური ცხოველ", "for my cat", "for my dog")),
    "digital": ("ციფრული პროდუქტები", ("ციფრულ", "digital", "cifrul", "ლიცენზი", "აუდიოწიგნ", "ე-წიგნ", "ebook", "e-book", "თამაშის კოდ")),
    "baby": ("ბავშვის ნივთები", ("ჩვილისთვის", "პატარისთვის ნივთ", "ბავშვის მოვლ", "newborn", "baby")),
}


def category_of(product_type: str) -> str:
    return PRODUCT_TYPES[product_type][0]


# Georgian typed with Latin letters is not standardised ("saCuqari", "sachuqari", "sachukari"),
# so both sides are reduced to the same rough spelling before comparing.
_TO_LATIN = str.maketrans("აბგდევზთიკლმნოპჟრსტუფქღყშჩცძწჭხჯჰ", "abgdevztiklmnopjrstupkgkscczcchjh")
_DIGRAPHS = (("ch", "c"), ("sh", "s"), ("ts", "c"), ("tz", "c"), ("dz", "z"), ("gh", "g"), ("kh", "h"), ("zh", "j"),
             ("ph", "p"))
_LOOSE = str.maketrans("qywxf", "kkchp")
_LATIN_GEORGIAN = re.compile(r"laram|\blari?\b|minda|tvis|sa[cC]h?u[qk]|miyid|miqid|msurs|damchird")


def rough(text: str) -> str:
    out = text.lower().translate(_TO_LATIN)
    for pair, single in _DIGRAPHS:
        out = out.replace(pair, single)
    return out.translate(_LOOSE)


def looks_latin_georgian(text: str) -> bool:
    return bool(_LATIN_GEORGIAN.search(text.lower()))


def mentions(text: str, stems: tuple[str, ...]) -> bool:
    """Does the text contain one of these word stems, in Georgian or in Latin-typed Georgian?"""
    lowered = text.lower()
    if any(s in lowered for s in stems):
        return True
    if not looks_latin_georgian(text):
        return False
    spelled = rough(lowered)
    return any(len(r := rough(s)) >= 4 and re.search(rf"(?<![a-z]){re.escape(r)}", spelled)
               for s in stems if not s.isascii())


# "E wigni", "ელ. წიგნი": the "e" counts only as a word of its own, never as the end of another word
_EBOOK = re.compile(
    r"(?<![a-zა-ჰ])(?:(?:e|ე)[ \-]?|(?:el|ელ)(?:\.[ ]?|[ \-]))(?:წიგნ|wign|tsign|cign)"
    r"|(?:ელექტრონულ\S*|el[ek]+tronul\S*|eleqtronul\S*|pdf)[ \-]?(?:წიგნ|wign|tsign|cign)")


_READER = re.compile(r"kindle|e-?reader|ე-?რიდერ|წამკითხ")  # the device that reads them, not a book


def _wants_ebook(text: str) -> bool:
    lowered = text.lower()
    return bool(_EBOOK.search(lowered)) and not _READER.search(lowered)


def types_in_text(text: str) -> list[str]:
    text = without_shop_names(text)
    found = [pt for pt, (_, _, _, stems) in PRODUCT_TYPES.items() if mentions(text, stems)]
    if _wants_ebook(text) and "ebook" not in found:
        found.append("ebook")
    # "wrist watch" and "game console" must not also read as a smartwatch or a toy game.
    if "wrist_watch" in found and "smartwatch" in found:
        found.remove("smartwatch")
    if "game_console" in found and "board_game" in found:
        found.remove("board_game")
    if "webcam" in found and "camera" in found:
        found.remove("camera")
    if "e_reader" in found and "book" in found:
        found.remove("book")
    if "electric_toothbrush" in found and "electric_shaver" in found:
        found.remove("electric_shaver")
    # a digital book is not a printed one or a reading device; a game code is not a board game
    if {"ebook", "audiobook"} & set(found):
        found = [t for t in found if t not in ("book", "e_reader")]
    if "ebook" in found and "audiobook" in found and "აუდიო" in text.lower() and "ციფრულ" not in text.lower():
        found.remove("ebook")
    if "game_code" in found:
        found = [t for t in found if t != "board_game"]
    return found


def categories_in_text(text: str) -> list[str]:
    text = without_shop_names(text)
    found = [c for c, (_, stems) in CATEGORIES.items() if mentions(text, stems)]
    kinds = types_in_text(text)
    if _wants_ebook(text) and "digital" not in found:
        found.append("digital")
    if "digital" in found:  # "digital book" and "game code" must not also open the bookshops and toy shops
        drop = ({"books"} if {"ebook", "audiobook"} & set(kinds) and "book" not in kinds else set())
        drop |= {"toys"} if "game_code" in kinds else set()
        found = [c for c in found if c not in drop]
    return found
