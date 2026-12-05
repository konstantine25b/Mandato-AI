"""The product master list for the test shops. Prices and ratings are invented.

Row format: ``KEY|type|brand|model|price in GEL|rating|tags``
"""

from __future__ import annotations

_ROWS = """
HP-JBL510|headphones|JBL|Tune 510BT|119|4.5|wireless on-ear gift
HP-SONY710|headphones|Sony|WH-CH520|139|4.6|wireless on-ear gift
HP-SCX20|headphones|Soundcore|Sport X20|129|4.4|wireless sport waterproof
HP-REDMI6|headphones|Xiaomi|Redmi Buds 6|79|4.2|wireless in-ear
HP-APP4|headphones|Apple|AirPods 4|449|4.8|wireless in-ear premium
HP-SONYXM|headphones|Sony|WH-1000XM5|899|4.9|wireless premium
HP-JBLWAVE|headphones|JBL|Wave Flex|149|4.3|wireless in-ear gift
HP-MARSH|headphones|Marshall|Major V|379|4.7|wireless on-ear premium gift
SP-JBLGO4|speaker|JBL|Go 4|134|4.7|portable waterproof gift
SP-JBLFL6|speaker|JBL|Flip 6|299|4.8|portable waterproof
SP-ANK2|speaker|Anker|SoundCore 2|109|4.5|portable gift
SP-XMINI|speaker|Xiaomi|Sound Pocket|69|4.1|portable
SP-JBLCLIP|speaker|JBL|Clip 5|179|4.6|portable waterproof travel gift
SP-SONYULT|speaker|Sony|ULT Field 1|329|4.6|portable waterproof
SW-AMZBIP|smartwatch|Amazfit|Bip 5|199|4.4|fitness gift
SW-REDW5|smartwatch|Xiaomi|Redmi Watch 5|239|4.5|fitness gift
SW-GALFE|smartwatch|Samsung|Galaxy Watch FE|499|4.6|premium
SW-APPSE|smartwatch|Apple|Watch SE|899|4.8|premium gift
SW-HUAFIT|smartwatch|Huawei|Watch Fit 3|329|4.5|fitness gift
FB-MIB9|fitness_band|Xiaomi|Smart Band 9|99|4.6|fitness waterproof gift
FB-HWB9|fitness_band|Huawei|Band 9|109|4.4|fitness
FB-GALFIT|fitness_band|Samsung|Galaxy Fit3|159|4.4|fitness
ER-KIN11|e_reader|Amazon|Kindle 11|369|4.8|reading gift
ER-KINPW|e_reader|Amazon|Kindle Paperwhite|549|4.9|reading premium gift
ER-POCKET|e_reader|PocketBook|Verse|399|4.5|reading
TB-REDPAD|tablet|Xiaomi|Redmi Pad SE|549|4.5|premium
TB-IPAD|tablet|Apple|iPad 11|1199|4.9|premium
TB-GALA9|tablet|Samsung|Galaxy Tab A9|499|4.4|family
TB-LENM11|tablet|Lenovo|Tab M11|529|4.3|office
PH-RN14|smartphone|Xiaomi|Redmi Note 14|599|4.5|phone
PH-GALA16|smartphone|Samsung|Galaxy A16|549|4.4|phone
PH-IPH16E|smartphone|Apple|iPhone 16e|1899|4.7|phone premium
PH-NOKIA|smartphone|Nokia|110 4G|89|4.1|phone
PH-POCOX7|smartphone|Poco|X7|899|4.5|phone
CM-INSTAX|camera|Fujifilm|Instax Mini 12|259|4.7|photo gift
CM-KODAK|camera|Kodak|PrintoMatic|229|4.2|photo gift
CM-CANR50|camera|Canon|EOS R50|2399|4.8|photo premium
PB-ANK10|powerbank|Anker|PowerCore 10000|89|4.7|travel gift
PB-XM20|powerbank|Xiaomi|Power Bank 20000|99|4.5|travel
PB-BAS30|powerbank|Baseus|Bipow 30000|149|4.4|travel
CH-ANK30|charger|Anker|Nano 30W|59|4.6|usb-c
CH-BAS65|charger|Baseus|GaN 65W|99|4.4|usb-c laptop
CH-SAM25|charger|Samsung|25W Adapter|49|4.5|usb-c
CS-APCASE|phone_case|Spigen|AirPods Case Fit|39|4.5|protection gift
CS-IPH16|phone_case|Spigen|iPhone 16 Ultra Hybrid|69|4.6|protection
CS-GALA|phone_case|Ringke|Galaxy A16 Fusion|35|4.4|protection
CB-ANKC|cable|Anker|USB-C Cable 1.8m|25|4.6|usb-c
CB-UGHDMI|cable|Ugreen|HDMI 2.1 Cable 2m|35|4.5|video
CB-UGLAN|cable|Ugreen|Cat6 Cable 5m|22|4.4|office
BP-XMCITY|backpack|Xiaomi|City Backpack 2|79|4.4|travel laptop
BP-TARG15|backpack|Targus|Laptop Backpack 15.6|129|4.5|laptop
BP-NORTH|backpack|The North Face|Borealis|329|4.8|travel premium
BP-DECQ|backpack|Quechua|NH100 20L|45|4.5|travel sport
MS-LOGM240|mouse|Logitech|M240 Silent|65|4.7|wireless office
MS-LOGMX|mouse|Logitech|MX Master 3S|329|4.9|wireless office premium
MS-RAZER|mouse|Razer|DeathAdder Essential|99|4.5|office
KB-LOGK380|keyboard|Logitech|K380|119|4.6|wireless office
KB-KEYK2|keyboard|Keychron|K2 Mechanical|349|4.7|wireless office
KB-LOGMK|keyboard|Logitech|MK295 Combo|129|4.5|wireless office
LT-LENIP3|laptop|Lenovo|IdeaPad Slim 3|1499|4.4|office
LT-ASUSVB|laptop|Asus|Vivobook 15|1699|4.5|office
LT-MBA13|laptop|Apple|MacBook Air 13|3199|4.9|premium
MN-XM24|monitor|Xiaomi|A24i Monitor|329|4.4|office
MN-LG27|monitor|LG|27UP650 4K|899|4.6|office premium
RT-TPAX|router|TP-Link|Archer AX23|179|4.5|office
RT-XMMESH|router|Xiaomi|Mesh AC1200|149|4.3|family
SD-SAMT7|external_drive|Samsung|T7 1TB SSD|329|4.8|office travel
SD-WD2TB|external_drive|WD|Elements 2TB|269|4.6|office
MC-FIFINE|microphone|Fifine|K669 USB|139|4.5|office
WC-LOGC270|webcam|Logitech|C270 HD|99|4.4|office
GC-SWITCH|game_console|Nintendo|Switch Lite|699|4.8|premium gift
GC-RETRO|game_console|Anbernic|RG35XX Handheld|189|4.4|gift portable
GC-PS5|game_console|Sony|PlayStation 5 Slim|1699|4.9|premium gift
WW-CASIO|wrist_watch|Casio|Vintage A158|119|4.7|gift
WW-SEIKO|wrist_watch|Seiko|5 Sports|429|4.8|premium gift
WW-GSHOCK|wrist_watch|Casio|G-Shock GA-2100|329|4.8|sport gift
WL-SECR|wallet|Secrid|Slim Wallet|139|4.6|gift
WL-TOMMY|wallet|Tommy Hilfiger|Leather Wallet|149|4.5|gift
SG-RAYB|sunglasses|Ray-Ban|Wayfarer|389|4.7|premium gift
SG-POLAR|sunglasses|Polaroid|PLD Classic|129|4.4|gift
UM-KNIRPS|umbrella|Knirps|T.200 Umbrella|99|4.6|travel gift
KT-PHIL93|kettle|Philips|HD9350 Kettle|99|4.5|kitchen
KT-XMSMART|kettle|Xiaomi|Electric Kettle 2|79|4.4|kitchen
KT-BOSCH|kettle|Bosch|TWK7203|159|4.6|kitchen
CF-DELD|coffee_maker|DeLonghi|Dedica EC685|549|4.7|kitchen premium
CF-PHIL|coffee_maker|Philips|HD7462 Drip|179|4.4|kitchen
CF-BIALET|coffee_maker|Bialetti|Moka Express 6|99|4.8|kitchen gift
LM-XMLAMP|desk_lamp|Xiaomi|Desk Lamp 1S|129|4.6|office gift
LM-BASLED|desk_lamp|Baseus|LED Reading Lamp|69|4.3|office
BL-BOSCH|blender|Bosch|VitaPower Blender|169|4.4|kitchen
BL-TEFAL|blender|Tefal|Hand Blender|109|4.3|kitchen
VC-XMG20|vacuum_cleaner|Xiaomi|Vacuum G20|349|4.5|family
VC-DYSON|vacuum_cleaner|Dyson|V12 Detect|1799|4.9|premium
VC-PHILRB|vacuum_cleaner|Philips|HomeRun Robot|699|4.4|family
AF-PHIL|air_fryer|Philips|Airfryer 3000|259|4.7|kitchen gift
AF-XM6|air_fryer|Xiaomi|Air Fryer 6L|229|4.5|kitchen
IR-TEFAL|iron|Tefal|Express Steam|119|4.5|family
MW-SAMS|microwave|Samsung|MS23 Microwave|299|4.5|kitchen
CW-TEFSET|cookware|Tefal|Ingenio Pan Set|249|4.7|kitchen gift
CW-IKEAPOT|cookware|Ikea|Pot Set 5pc|129|4.3|kitchen
BD-COTTON|bedding|Dormeo|Cotton Bedding Set|139|4.5|family gift
TW-BATH|towels|Zara Home|Towel Set|79|4.4|family gift
BK-VEPXIS|book|პალიტრა L|ვეფხისტყაოსანი, საჩუქრად|45|4.9|georgian gift
BK-ATOMIC|book|სულაკაური|ატომური ჩვევები|28|4.7|gift
BK-HOBBIT|book|დიოგენე|ჰობიტი|32|4.9|gift family
BK-SAPIENS|book|არტანუჯი|საპიენსი|38|4.8|gift
BK-DATA|book|სულაკაური|დათა თუთაშხია|34|4.9|georgian gift
BK-LITTLE|book|ინტელექტი|პატარა პრინცი|18|4.9|gift family
BK-POTTER|book|სულაკაური|ჰარი პოტერი, ნაწილი 1|27|4.9|gift family
BK-COOK|book|პალიტრა L|ქართული სამზარეულო|55|4.7|georgian gift kitchen
BG-CATAN|board_game|Kosmos|Catan|119|4.8|family gift
BG-DIXIT|board_game|Libellud|Dixit|99|4.7|family gift
BG-MONOP|board_game|Hasbro|Monopoly Classic|89|4.6|family gift
BG-UNO|board_game|Mattel|Uno|19|4.7|family gift
BG-CHESS|board_game|Philos|Wooden Chess Set|79|4.6|family gift
BG-CODEN|board_game|CGE|Codenames|65|4.8|family gift
CN-LEGOFL|construction_set|LEGO|Botanicals Flower Bouquet|189|4.9|gift decor
CN-LEGOTECH|construction_set|LEGO|Technic Race Car|219|4.8|gift premium
CN-LEGOCITY|construction_set|LEGO|City Police Station|129|4.7|gift family
CN-LEGOSW|construction_set|LEGO|Star Wars X-Wing|179|4.9|gift
CN-LEGOCL|construction_set|LEGO|Classic Brick Box|89|4.8|gift family
CN-PLAYM|construction_set|Playmobil|Fire Station|159|4.5|family
RC-CARRERA|rc_car|Carrera|RC Buggy 1:16|159|4.5|gift outdoor
RC-HOTW|rc_car|Hot Wheels|RC Monster Truck|99|4.4|gift
RC-TRAXX|rc_car|Traxxas|Slash 1:16|599|4.8|premium outdoor
DR-DJINEO|drone|DJI|Neo Mini Drone|629|4.8|gift premium photo
DR-HOLY|drone|Holy Stone|HS175 Drone|199|4.4|gift outdoor
DR-SYMA|drone|Syma|X5C Starter Drone|119|4.1|gift outdoor
TP-CARRERA|toy_plane|Carrera|RC Sky Glider|139|4.5|gift outdoor
TP-REVELL|toy_plane|Revell|Airbus A380 ასაწყობი|89|4.6|gift
TP-DICKIE|toy_plane|Dickie|Air Patrol Jet|55|4.3|gift family
PZ-RAVEN|puzzle|Ravensburger|თბილისის პაზლი 1000|55|4.7|gift family georgian
PZ-CLEM|puzzle|Clementoni|Mountain View 500|29|4.5|family
PZ-3D|puzzle|Wrebbit|3D Castle Puzzle|89|4.6|gift
PL-BEAR|plush_toy|Steiff|Teddy Bear 40cm|85|4.6|gift
PL-JELLY|plush_toy|Jellycat|Bashful Bunny|99|4.8|gift
PL-PIKA|plush_toy|Pokemon|Pikachu 30cm|59|4.7|gift
DL-BARBIE|doll|Barbie|Dreamtopia Doll|59|4.6|gift
DL-BABYB|doll|Baby Born|Interactive Doll|189|4.5|gift
PF-VERS|perfume|Versace|Bright Crystal 50ml|219|4.7|gift
PF-CKONE|perfume|Calvin Klein|CK One 100ml|139|4.5|gift
PF-BOSS|perfume|Hugo Boss|Bottled 50ml|189|4.6|gift
HD-PHIL|hair_dryer|Philips|BHD340 Dryer|109|4.5|care
HD-DYSON|hair_dryer|Dyson|Supersonic|1399|4.9|care premium
HD-REM|hair_dryer|Remington|D3190 Dryer|79|4.3|care
HS-BRAUN|electric_shaver|Braun|Series 5|229|4.6|care gift
HS-PHIL1|electric_shaver|Philips|OneBlade 360|129|4.5|care gift
CO-NIVEA|cosmetics_set|Nivea|Care Gift Set|49|4.5|care gift
CO-RITU|cosmetics_set|Rituals|Sakura Gift Set|119|4.8|care gift premium
CO-LOREAL|cosmetics_set|L'Oreal|Revitalift Set|99|4.4|care gift
TB-ORALB|electric_toothbrush|Oral-B|Vitality Pro|89|4.5|care
TB-SONIC|electric_toothbrush|Philips|Sonicare 3100|169|4.7|care gift
SP-ADIBALL|ball|Adidas|UCL Football|79|4.6|sport outdoor gift
SP-SPALD|ball|Spalding|TF-250 Basketball|95|4.7|sport outdoor
SP-MIKASA|ball|Mikasa|V200W Volleyball|149|4.8|sport
SP-YOGA|yoga_mat|Reebok|Yoga Mat 6mm|69|4.5|sport
SP-YOGAPR|yoga_mat|Manduka|Pro Mat|289|4.8|sport premium
SP-BOTTLE|water_bottle|Contigo|Autoseal 750ml|45|4.6|sport travel gift
SP-HYDRO|water_bottle|Hydro Flask|Standard 621ml|119|4.8|sport travel gift
SP-DUMB|dumbbells|Domyos|Dumbbell Set 20kg|189|4.6|sport
SP-DUMBAD|dumbbells|Bowflex|Adjustable 24kg|899|4.8|sport premium
SP-BIKE|bicycle|Btwin|Rockrider ST100|749|4.6|sport outdoor
SP-KIDBIKE|bicycle|Btwin|Kids Bike 16"|329|4.5|sport outdoor family
SP-SCOOT|scooter|Oxelo|Mid 7 Scooter|189|4.6|outdoor family
SP-TENT|tent|Quechua|MH100 2-person|169|4.5|outdoor travel
SP-RACKET|racket|Wilson|Tennis Racket Pro|219|4.5|sport
CL-NIKEAIR|sneakers|Nike|Air Max SC|279|4.6|sport
CL-ADIRUN|sneakers|Adidas|Runfalcon 5|179|4.5|sport
CL-NBALL|sneakers|New Balance|574 Classic|329|4.7|gift
CL-PUMAT|t_shirt|Puma|Essentials T-Shirt|49|4.4|sport
CL-UNIQ|t_shirt|Uniqlo|Cotton T-Shirt|35|4.5|family
CL-NIKEHOOD|hoodie|Nike|Club Fleece Hoodie|189|4.7|gift
CL-ADIHOOD|hoodie|Adidas|Essentials Hoodie|159|4.5|gift
CL-COLUM|jacket|Columbia|Powder Lite Jacket|389|4.7|outdoor
CL-DECJ|jacket|Quechua|Rain Jacket|69|4.4|outdoor travel
CL-SOCKS|socks|Nike|Everyday Socks 6pk|45|4.6|gift
ST-MOLE|notebook|Moleskine|Classic Notebook|69|4.7|office gift
ST-LEUCH|notebook|Leuchtturm|A5 Dotted|75|4.8|office gift
ST-PARKER|pen|Parker|Jotter Ballpoint|59|4.7|office gift
ST-LAMY|pen|Lamy|Safari Fountain Pen|109|4.8|office gift
ST-FABER|art_set|Faber-Castell|Colour Pencils 60|89|4.8|gift family
ST-ARTBOX|art_set|Crayola|Creativity Case|79|4.5|gift family
PT-ROYAL|pet_food|Royal Canin|Cat Food 2kg|65|4.7|care
PT-PEDI|pet_food|Pedigree|Dog Food 3kg|39|4.4|care
PT-BED|pet_accessory|Trixie|Pet Bed M|79|4.5|family
PT-LEASH|pet_accessory|Flexi|Retractable Leash|55|4.6|outdoor
BB-CHICCO|stroller|Chicco|Liteway Stroller|449|4.6|family
BB-CARSEAT|car_seat|Cybex|Solution Car Seat|599|4.8|family
BB-BOTTLES|baby_care|Philips Avent|Bottle Starter Set|99|4.7|family gift
BB-MONIT|baby_care|Motorola|Baby Monitor|229|4.4|family
GC-GIFT50|gift_card|საჩუქარი|სასაჩუქრე ბარათი 50|50|4.0|voucher
GC-GIFT100|gift_card|საჩუქარი|სასაჩუქრე ბარათი 100|100|4.0|voucher
GR-BEANS|coffee_beans|Lavazza|Qualita Oro 1kg|69|4.7|coffee
GR-ILLY|coffee_beans|Illy|Classico 250g|39|4.8|coffee gift
GR-CHOCO|chocolate_box|ბარამბო|საჩუქრის ნაკრები 500გ|42|4.6|gift georgian
GR-LINDT|chocolate_box|Lindt|Lindor Box 337g|49|4.8|gift
GR-TEA|tea|Ahmad|Tea Collection Box|29|4.5|gift
GR-GURIA|tea|გურია|მთის ჩაის ნაკრები|35|4.6|gift georgian
"""


def rows() -> list[tuple[str, str, str, str, int, float, list[str]]]:
    out = []
    for line in _ROWS.strip().splitlines():
        key, ptype, brand, model, price, rating, tags = line.split("|")
        out.append((key, ptype, brand, model, int(price), float(rating), tags.split()))
    return out
