"""Clicks through the demo in a real browser against the running services.

    python scripts/run_all.py          # in one terminal
    python scripts/ui_check.py         # in another (resets the demo data!)

    python scripts/ui_check.py --devnet   # starts its own devnet copy; pays 2.01 test USDC and refunds the 2

Screenshots go to --out (default: data/screenshots). Exits non-zero on failure.
"""

from __future__ import annotations

import argparse
import re
import sys
import time
from pathlib import Path

import httpx
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page, expect, sync_playwright

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

if "--devnet" in sys.argv:
    sys.path.insert(0, str(ROOT / "scripts"))
    import solana_stack

    solana_stack.environment()

from common.config import data_dir, get_settings  # noqa: E402

GIFT, SPORT = 0, 1  # indexes of the example chips on the user screen


def devnet(out: Path, theme: str = "day") -> None:
    """The fifth Home button on real Solana devnet: every Explorer link shown must carry a real signature."""
    sys.path.insert(0, str(ROOT / "scripts"))
    from solana_check import tx_facts
    from solana_stack import Stack

    stack = Stack()
    settings = stack.settings
    base = settings.core_url
    out.mkdir(parents=True, exist_ok=True)
    expect.set_options(timeout=150_000)
    link = re.compile(r"^https://explorer\.solana\.com/tx/[1-9A-HJ-NP-Za-km-z]{80,90}\?cluster=devnet$")
    errors: list[str] = []
    try:
        stack.start()
        with httpx.Client(base_url=base, timeout=150) as api, sync_playwright() as pw:
            token = api.post("/api/auth/login", json={"role": "user", "secret": settings.user_passcode}).json()["token"]
            auth = {"authorization": f"Bearer {token}"}
            api.post("/api/demo/reset", json={"with_history": True}, headers=auth).raise_for_status()
            browser = pw.chromium.launch()
            secrets = {"user": settings.user_passcode, "bank": settings.bank_pin, "operator": settings.operator_passcode,
                       "merchant": settings.merchant_passcode}

            def open_page(route: str, *roles: str, width: int = 1440) -> Page:
                page = browser.new_page(viewport={"width": width, "height": 1000})
                page.set_default_timeout(150_000)
                page.add_init_script(f"localStorage.setItem('mandato.theme', '{theme}')")
                page.on("pageerror", lambda e: errors.append(f"{route}: {e}"))
                page.goto(f"{base}/#/{route}")
                for role in roles:
                    page.get_by_test_id(f"{role}-secret").fill(secrets[role])
                    page.keyboard.press("Enter")
                    expect(page.get_by_test_id(f"{role}-secret")).to_have_count(0)
                return page

            def shot(page: Page, name: str) -> None:
                time.sleep(0.6)
                page.screenshot(path=out / f"{name}.png", full_page=True)
                print(f"  ok {name}")

            def real(locator) -> str:
                expect(locator.first).to_be_visible()
                href = locator.first.get_attribute("href")
                assert href and link.match(href), f"not a devnet signature link: {href}"
                facts = tx_facts(href.split("/tx/")[1].split("?")[0])
                assert facts["err"] is None, facts
                return href

            user = open_page("customer/agent", "user")
            user.goto(f"{base}/#/")
            user.get_by_role("button", name="Solana: USDC გადახდა აგენტისთვის").click()
            user.get_by_role("button", name="ვადასტურებ და ვიწყებ ძებნას →").click()
            sheet = user.get_by_role("dialog", name="bank confirmation")
            expect(sheet.get_by_test_id("solana_wallet")).to_be_checked()
            sheet.get_by_test_id("pin").fill(settings.bank_pin)
            sheet.get_by_role("button", name="ვადასტურებ").click()
            decide = user.get_by_role("region", name="decision")
            expect(decide.get_by_test_id("solana-tag")).to_contain_text("Devnet")
            expect(decide.get_by_test_id("solana-tag")).not_to_contain_text("სიმულაცია")
            shot(user, "devnet-1-question")
            decide.get_by_role("button", name="კი, მიყიდე").click()
            paid = user.locator(".card.bought")
            expect(paid).to_have_count(1)
            paid.locator("summary").filter(has_text="რატომ?").first.click()
            payment = real(paid.get_by_test_id("solana-proof").locator("a[href*='/tx/']"))
            expect(paid.get_by_test_id("solana-proof").locator("a[href*='/tx/']")).to_have_count(2)  # payment and memo
            expect(paid.get_by_test_id("receipt-badge")).to_contain_text("ქვითარი ბლოკჩეინზე · დადასტურებული")
            expect(paid.get_by_test_id("receipt-badge")).not_to_contain_text("სიმულაცია")
            expect(paid.get_by_test_id("solana-proof")).to_contain_text("რეესტრთან ემთხვევა")
            tag = paid.get_by_test_id("solana-tag").first
            expect(tag).to_contain_text("Devnet")
            real(tag.locator("a[href*='/tx/']"))  # the tag itself opens the payment
            user.locator("details.task-details > summary").click()
            expect(user.get_by_test_id("trace")).to_contain_text("მაღაზიამ მოითხოვა 2.00 USDC (x402)")
            expect(user.get_by_test_id("trace")).to_contain_text("Mandato AI-მ ხელი მოაწერა")
            shot(user, "devnet-2-decision-card")

            user.goto(f"{base}/#/customer/orders")
            order = user.locator("details.order").filter(has_text="ვეფხისტყაოსანი").first
            order.locator("summary").first.click()
            assert real(order.get_by_test_id("solana-proof").locator("a[href*='/tx/']")) == payment
            shot(user, "devnet-3-orders")

            operator = open_page("mandato/overview", "operator")
            feed = operator.get_by_test_id("feed")
            real(feed.locator("a[href*='explorer.solana.com']"))
            shot(operator, "devnet-4-bank-feed")

            operator.get_by_role("group", name="Payment rails").get_by_role("button", name="Solana").click()
            operator.locator("summary").filter(has_text="ტექნიკური დეტალები").first.click()
            status = operator.get_by_test_id("solana-status")
            expect(status).to_contain_text("RPC პასუხობს")
            expect(status.get_by_role("cell", name="კი", exact=True)).to_have_count(3)  # RPC, devnet genesis, facilitator
            shot(operator, "devnet-4b-bank-status")

            # the bank's Audit page: open the proof from there and read the chain against the receipt
            operator.goto(f"{base}/#/mandato/audit")
            audited = operator.get_by_test_id("audit-row").filter(has_text="ვეფხისტყაოსანი").first
            expect(audited).to_contain_text("2.00 USDC")
            explorer = audited.get_by_role("link", name="Solana Explorer")
            assert real(explorer) == payment, "the bank's link is not the customer's"
            anchored = real(audited.get_by_role("link", name="memo"))
            expect(audited.get_by_test_id("receipt-badge")).to_have_text("ქვითარი შემოწმდა · ბლოკჩეინზე")
            assert audited.locator(".proof > *").count() == 2
            with operator.expect_popup() as opened:
                explorer.click()
            assert opened.value.url == payment, opened.value.url
            opened.value.close()
            office = {"authorization": "Bearer " + api.post(
                "/api/auth/login", json={"role": "operator", "secret": settings.operator_passcode}).json()["token"]}
            line = next(r for r in api.get("/api/operator/customers/demo-user/transactions?rail=solana_usdc",
                                           headers=office).json() if r["kind"] == "purchase" and r["solana"])
            full = api.get(f"/api/operator/proposals/{line['proposal_id']}", headers=office).json()
            entry = next(e for e in full["receipts"] if e["type"] == "SOLANA_PAID")
            signature = payment.split("/tx/")[1].split("?")[0]
            paid_facts = tx_facts(signature)
            memo_facts = tx_facts(anchored.split("/tx/")[1].split("?")[0])
            wanted = f"mandato:v1:{line['proposal_id']}:{entry['hash']}:{signature}"
            assert entry["payload"]["signature"] == signature == line["solana"]["signature"], entry["payload"]
            assert [t["amount"] for t in paid_facts["transfers"]] == [2_000_000], paid_facts["transfers"]
            assert line["usdc"] == 2.0 == entry["payload"]["amount_usdc"] and line["receipt_hash"] == entry["hash"]
            assert any(wanted in str(m) for m in memo_facts["memos"]), memo_facts["memos"]
            print(f"  audit: signature {signature[:12]} = receipt; on chain 2.00 USDC; memo names receipt {entry['hash'][:16]}")
            shot(operator, "devnet-4f-bank-audit")
            audited.get_by_role("button", name="დეტალები").click()
            expect(operator.get_by_role("dialog", name="intent receipt")).to_contain_text("ჯაჭვი მთელია")
            shot(operator, "devnet-4g-bank-audit-detail")
            operator.goto(f"{base}/#/mandato/overview")

            user.goto(f"{base}/#/customer/wallet")
            wallet = user.get_by_test_id("wallet")
            expect(wallet).to_contain_text("SOL")
            real_address = wallet.locator("a[href*='/address/']")
            expect(real_address).to_have_count(1)
            expect(user.get_by_test_id("activity").get_by_test_id("receipt-badge").first).to_contain_text("ქვითარი ბლოკჩეინზე")
            expect(user.get_by_test_id("wallet-row").first.get_by_role("link", name="ქვითარი")).to_be_visible()
            user.locator("summary").filter(has_text="დეტალები").first.click()
            expect(user.locator("img.qr")).to_be_visible()
            shot(user, "devnet-4c-wallet")
            user.set_viewport_size({"width": 390, "height": 844})
            shot(user, "devnet-4d-wallet-phone")
            assert user.evaluate("document.documentElement.scrollWidth - window.innerWidth") <= 0, "the wallet scrolls sideways"
            user.goto(f"{base}/#/customer/orders")
            user.locator("details.order summary").first.click()
            shot(user, "devnet-4e-orders-phone")
            user.set_viewport_size({"width": 1440, "height": 1000})
            user.goto(f"{base}/#/customer/orders")

            bank = open_page("customer/bank-app", "user", "bank", width=520)
            expect(bank.locator(".phone")).to_contain_text("USDC")
            shot(bank, "devnet-5-wallet")

            # send the money back, from the screen, and show the refund's own link
            bought = next(p for p in api.get("/api/orders", headers=auth).json()
                          if p["solana"] and not p["solana"]["micro"])
            api.post(f"/api/proposals/{bought['id']}/refund", json={}, headers=auth).raise_for_status()
            seller = open_page("merchant", "merchant")
            seller.get_by_label("shop", exact=True).select_option("digishelf")
            row = seller.get_by_test_id("store-order").filter(has_text="ვეფხისტყაოსანი").first
            expect(row).to_contain_text("დაბრუნების მოთხოვნა")
            real(row.locator("a[href*='/tx/']"))
            shot(seller, "devnet-5b-store-orders")
            row.get_by_role("button", name="დაბრუნება", exact=True).click()
            dialog = seller.get_by_role("dialog", name="თანხის დაბრუნება")
            shot(seller, "devnet-5c-store-refund")
            dialog.get_by_role("button", name="დაბრუნება", exact=True).click()
            expect(row).to_contain_text("დაბრუნებული")
            seller.get_by_role("tab", name="საფულე").click()
            expect(seller.get_by_test_id("store-wallet")).to_contain_text("შექმნილია")
            expect(seller.get_by_test_id("match")).to_contain_text("ემთხვევა")
            shot(seller, "devnet-5d-store-reconciliation")
            user.reload()
            order = user.locator("details.order").filter(has_text="ვეფხისტყაოსანი").first
            order.locator("summary").first.click()
            links = order.get_by_test_id("solana-proof").locator("a[href*='/tx/']")
            expect(links).to_have_count(3)
            refund = links.nth(2).get_attribute("href")
            assert refund and link.match(refund) and refund != payment
            shot(user, "devnet-6-refunded")
            operator.goto(f"{base}/#/mandato/audit")
            back = operator.locator("[data-testid=audit-row][data-kind=refund]").first
            assert real(back.get_by_role("link", name="Solana Explorer")) == refund, "the bank's refund link is not the customer's"
            shot(operator, "devnet-6b-bank-audit-refund")
            print(f"  payment {payment}\n  refund  {refund}")
            browser.close()
    finally:
        stack.close()
    if errors:
        raise SystemExit("UI errors:\n" + "\n".join(errors))
    print("UI check passed (devnet)")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--devnet", action="store_true", help="pay on Solana devnet and check the real Explorer links")
    parser.add_argument("--out", default=str(data_dir() / "screenshots"))
    parser.add_argument("--timeout", type=float, default=20, help="seconds per step (raise for real models)")
    parser.add_argument("--theme", choices=("day", "night"), default="day")
    args = parser.parse_args()
    if args.devnet:
        devnet(Path(args.out), args.theme)
        return
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    settings = get_settings()
    base = settings.core_url
    wait = args.timeout * 1000
    expect.set_options(timeout=wait)

    with httpx.Client(base_url=base, timeout=30) as api:
        token = api.post("/api/auth/login", json={"role": "user", "secret": settings.user_passcode}).json()["token"]
        auth = {"authorization": f"Bearer {token}"}
        api.post("/api/demo/reset", json={"with_history": True}, headers=auth).raise_for_status()
        # start as someone who has not entered an address yet
        profile = api.get("/api/user/profile", headers=auth).json()["profile"]
        api.put("/api/user/profile", headers=auth, json={"profile": {**profile, "delivery_address": ""},
                                                    "pin": settings.bank_pin}).raise_for_status()

    errors: list[str] = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch()

        secrets = {"user": settings.user_passcode, "bank": settings.bank_pin, "operator": settings.operator_passcode,
                   "merchant": settings.merchant_passcode}

        def open_page(route: str, *roles: str, width: int = 1440) -> Page:
            page = browser.new_page(viewport={"width": width, "height": 1000})
            page.add_init_script(f"localStorage.setItem('mandato.theme', '{args.theme}')")
            page.set_default_timeout(wait)
            page.on("pageerror", lambda e: errors.append(f"{route}: {e}"))
            page.on("console", lambda m: m.type == "error" and errors.append(f"{route}: {m.text}"))
            page.goto(f"{base}/#/{route}")
            for role in roles:
                page.get_by_test_id(f"{role}-secret").fill(secrets[role])
                page.keyboard.press("Enter")
                expect(page.get_by_test_id(f"{role}-secret")).to_have_count(0)
            return page

        home = open_page("")
        expect(home.get_by_role("heading", level=1)).to_have_text("Mandato AI წყვეტს, გადაიხადოს AI აგენტმა, გკითხოთ თუ დაბლოკოს.")
        expect(home.get_by_test_id("counters")).to_have_count(0)  # nothing decided yet: no "0 / 0"
        user = open_page("customer/agent", "user")
        bank = open_page("customer/bank-app", "user", "bank", width=520)
        shop = open_page("lab", "user")
        lab = open_page("lab", "user")
        decide = user.get_by_role("region", name="decision")

        def shot(page: Page, name: str) -> None:
            time.sleep(0.4)
            page.screenshot(path=out / f"{name}.png", full_page=True)
            print(f"  ok {name}")

        def more(scope, title: str) -> None:
            """Open a collapsed section by its title."""
            scope.locator("summary").filter(has_text=title).first.click()

        def part(page: Page, title: str) -> None:
            """Open one sub-card of the bank's Advanced section."""
            page.locator("details.sub > summary").filter(has=page.get_by_text(title, exact=True)).click()

        def fits_screens(page: Page, name: str, screens: float = 1.6) -> None:
            """The collapsed view, measured on a 1440 x 900 desktop."""
            if page.viewport_size["width"] < 1000:
                return
            page.set_viewport_size({"width": 1440, "height": 900})
            time.sleep(0.3)
            tall = page.evaluate("document.querySelector('main').getBoundingClientRect().bottom + window.scrollY") / 900
            print(f"  .. {name}: {tall:.2f} screens")
            if tall > screens:
                errors.append(f"{name} is {tall:.2f} screens tall when collapsed")
            page.set_viewport_size({"width": 1440, "height": 1000})

        def crypto_screens(page: Page, feed_page: Page, home_page: Page, size: str) -> None:
            """The wallet page, the rail choice, the bank feed filtered to Solana and the rails row on Home."""
            page.goto(f"{base}/#/customer/wallet")
            expect(page.get_by_role("heading", level=1)).to_have_text("ჩემი კრიპტო საფულე")
            expect(page.locator(".subnav a.on")).to_have_text("ჩემი კრიპტო საფულე")
            expect(page.get_by_test_id("wallet")).to_contain_text("Solana საფულე")  # the card inside keeps its name
            expect(page.get_by_test_id("wallet")).to_contain_text("USDC")
            expect(page.get_by_test_id("wallet")).to_contain_text("სიმულაცია")
            expect(page.locator("main")).not_to_contain_text(re.compile("devnet", re.I))
            expect(page.get_by_test_id("activity")).to_contain_text("გადახდა")
            expect(page.get_by_test_id("wallet-row")).to_have_count(2)  # B1: the book and the price check, one row each
            checks = page.get_by_test_id("wallet-row").filter(has_text="ფასის შემოწმება ×1")
            expect(checks).to_have_count(1)  # A5: grouped
            assert checks.inner_text().count("0.01 USDC") == 1, f"the amount is said twice: {checks.inner_text()!r}"
            expect(page.get_by_test_id("activity")).not_to_contain_text("ქვითრის ჩანაწერი")
            expect(page.get_by_test_id("wallet-row").first.get_by_test_id("receipt-badge")).to_contain_text("ქვითარი ბლოკჩეინზე")
            expect(page.locator("a[href*='explorer.solana.com']")).to_have_count(0)
            more(page.locator(".wallet-page"), "დეტალები")
            expect(page.locator(".wallet-page")).to_contain_text("ფასის შემოწმებას აგენტი თავად იხდის, თუ: ავტომატურად ≤ 0.05 USDC")
            shot(page, f"49-wallet-{size}")
            feed_page.goto(f"{base}/#/mandato/overview")
            feed_page.reload()
            feed_page.get_by_role("group", name="Payment rails").get_by_role("button", name="Solana").click()
            rows = feed_page.get_by_test_id("feed").locator("li")
            expect(rows.first).to_contain_text("USDC")
            expect(feed_page.get_by_test_id("feed").get_by_test_id("solana-tag")).to_have_count(rows.count())
            more(feed_page.locator(".bank-overview"), "ტექნიკური დეტალები")
            expect(feed_page.get_by_test_id("solana-status")).to_contain_text("სიმულაცია")
            shot(feed_page, f"50-bank-feed-solana-{size}")
            home_page.goto(f"{base}/#/")
            diagram = home_page.get_by_role("group", name="ვინ რას აკეთებს")
            for text in ("Payment rails", "TBC ბარათი", "Solana USDC"):
                expect(diagram).to_contain_text(text)
            shot(home_page, f"51-home-rails-{size}")
            # a task that could be paid either way shows the two choices; a download-only one says so
            with httpx.Client(base_url=base, timeout=60) as api:
                draft = api.post("/api/mandates/compile", headers=auth, json={"user_text": "ციფრული წიგნი 60 ლარამდე"}).json()["mandate"]
                # still on the wallet page: nothing there can overwrite which task opens next
                page.evaluate(f"localStorage.setItem('mandato.open', '{draft['id']}')")
                page.goto(f"{base}/#/customer/agent")
                expect(page.get_by_test_id("rail-only")).to_contain_text("ციფრულ ნივთებს ამ მაღაზიებში USDC-ით (Solana) იხდით")  # B2
                expect(page.get_by_test_id("price-check-note")).to_contain_text("ფასების შესადარებლად აგენტმა შეიძლება დახარჯოს მაქს. 0.50 USDC (≈")  # B1
                small = api.post("/api/mandates/compile", headers=auth, json={"user_text": "ციფრული წიგნი 10 ლარამდე"}).json()["mandate"]
                assert small["may_pay_price_checks"], small
                page.goto(f"{base}/#/customer/wallet")
                page.evaluate(f"localStorage.setItem('mandato.open', '{small['id']}')")
                page.goto(f"{base}/#/customer/agent")
                expect(page.get_by_test_id("price-check-note")).to_contain_text("ფასების შესადარებლად აგენტმა შეიძლება დახარჯოს")
                shot(page, f"52a-price-check-note-{size}")
                draft = api.post("/api/mandates/compile", headers=auth, json={"user_text": "ციფრული წიგნი 60 ლარამდე"}).json()["mandate"]
                page.goto(f"{base}/#/customer/wallet")
                page.evaluate(f"localStorage.setItem('mandato.open', '{draft['id']}')")
                page.goto(f"{base}/#/customer/agent")
                mixed = {**draft["constraints"], "categories": ["digital", "books"], "product_types": [],
                         "allowed_merchants": ["digishelf", "bookhouse"]}
                api.put(f"/api/mandates/{draft['id']}", headers=auth, json=mixed).raise_for_status()
            page.reload()  # a fresh page offers the draft to be continued; it does not open it by itself
            page.get_by_test_id("continue-draft").get_by_role("button", name=re.compile("^გაგრძელება")).click()
            choice = page.get_by_test_id("rail-choice")
            expect(choice).to_contain_text("რით გადავიხადოთ?")
            options = choice.get_by_role("radio")
            expect(options).to_have_count(3)
            expect(choice.get_by_role("radio", checked=True)).to_have_count(1)  # a real single choice
            expect(choice.get_by_role("radio", name="ორივე")).to_be_checked()
            expect(choice).to_contain_text("ორივე: ბარათით ჩვეულებრივ მაღაზიებში, USDC-ით კრიპტო მაღაზიებში")
            choice.get_by_role("radio", name="USDC (Solana)").click()
            expect(choice.get_by_role("radio", name="ორივე")).not_to_be_checked()
            summary = page.get_by_test_id("summary")  # A7
            expect(summary).to_contain_text("სულ არაუმეტეს")
            expect(summary).not_to_contain_text("შეცვლილი წესები")
            assert summary.locator("b").count() >= 1, "A7: the edited part is not marked"
            shot(page, f"52-rail-choice-{size}")

        def store_screens(customer: Page, seller: Page, banker: Page, size: str) -> None:
            """The merchant console of a USDC shop after one agent purchase there, and the bank's side of it."""
            with httpx.Client(base_url=base, timeout=30) as api:
                task = next(p for p in api.get("/api/orders", headers=auth).json() if p["merchant_id"] == "digishelf")["mandate_id"]
            customer.goto(f"{base}/#/customer/orders")
            expect(customer.locator(".lead")).to_have_text(
                "ამანათზე პრობლემისას თანხა თავისით ბრუნდება; ციფრულ ნივთზე დაბრუნებას მაღაზია განიხილავს.")  # A10
            expect(customer.locator("details.order").first).to_be_visible()
            expect(customer.locator("body")).not_to_contain_text("ფასების შედარება, ერთი მოთხოვნა")  # A5
            expect(customer.get_by_role("button", name=re.compile("^ყველა"))).to_contain_text("(1)")
            customer.evaluate(f"localStorage.setItem('mandato.open', '{task}')")
            customer.goto(f"{base}/#/customer/agent")
            paid = customer.locator(".card.bought")
            paid.get_by_role("button", name="დაბრუნების მოთხოვნა").click()
            confirm = paid.get_by_test_id("refund-confirm")  # A2: asked why before anything is sent
            send = confirm.get_by_role("button", name="მოთხოვნის გაგზავნა")
            expect(send).to_be_disabled()
            expect(confirm.get_by_role("radio")).to_have_count(3)
            confirm.get_by_role("radio", name="სხვა მიზეზი").click()
            expect(confirm.get_by_label("refund reason")).to_be_visible()
            expect(send).to_be_disabled()
            confirm.get_by_role("radio", name="არ ჩამოიტვირთა / არ მუშაობს").click()
            shot(customer, f"53c-refund-confirm-{size}")
            send.click()
            expect(paid.get_by_test_id("refund-wait")).to_have_text("დაბრუნების მოთხოვნა გაგზავნილია · მაღაზიის პასუხს ველოდებით")  # A1
            expect(paid).to_have_count(1)
            expect(customer.get_by_role("button", name=re.compile("თავიდან ძებნა|ძებნის დაწყება"))).to_have_count(0)
            expect(customer.locator("details.others")).to_have_count(0)
            expect(customer.locator(".found")).to_have_count(0)
            shot(customer, f"53d-refund-waiting-{size}")
            customer.goto(f"{base}/#/customer/orders")
            mine = customer.locator("details.order").filter(has_text="ვეფხისტყაოსანი").first
            expect(mine.get_by_test_id("refund-chip")).to_have_text("დაბრუნება: მოლოდინში")  # A4
            mine.locator("summary").first.click()
            expect(mine.get_by_test_id("download").get_by_role("button", name="ჩამოტვირთვა")).to_be_disabled()
            seller.goto(f"{base}/#/merchant")
            seller.reload()  # this window was opened before the request: A7 is about what opening the console shows
            expect(seller.get_by_label("shop", exact=True)).to_have_value("digishelf")  # A7: opens where someone waits
            expect(seller.get_by_label("shop", exact=True).locator("option[value=digishelf]")).to_have_text("ციფრული თარო · 1 მოთხოვნა")
            expect(seller.get_by_test_id("reputation")).to_contain_text("Merchant score")  # B3: one line above the tabs
            assert seller.get_by_test_id("reputation").bounding_box()["height"] < (60 if size == "phone" else 30)
            expect(seller.get_by_role("tab", name=re.compile("^შეკვეთები"))).to_have_attribute("aria-selected", "true")
            expect(seller.get_by_test_id("waiting-count")).to_have_text("1")
            expect(seller.get_by_test_id("store-order").first).to_contain_text("დაბრუნების მოთხოვნა")  # pending on top
            expect(seller.locator("body")).not_to_contain_text("შენიშვნა არ არის")  # A9
            expect(seller.locator("body")).not_to_contain_text("download://")
            row = seller.get_by_test_id("store-order").filter(has_text="ვეფხისტყაოსანი").first
            expect(row).to_contain_text("დაბრუნების მოთხოვნა")
            expect(row).to_contain_text("2.00 USDC")
            expect(row.get_by_test_id("buyer-reason")).to_contain_text("არ ჩამოიტვირთა / არ მუშაობს")  # A2
            shot(seller, f"54-store-orders-{size}")
            row.get_by_role("button", name="უარი + მიზეზი").click()
            row.get_by_label("refusal reason").fill("ფაილი უკვე ჩამოტვირთულია")
            row.get_by_role("button", name="უარის გაგზავნა").click()
            expect(row).to_contain_text("უარი დაბრუნებაზე")
            customer.reload()
            mine = customer.locator("details.order").filter(has_text="ვეფხისტყაოსანი").first
            expect(mine.get_by_test_id("refund-chip")).to_have_text("დაბრუნება: უარი")  # A4
            mine.locator("summary").first.click()
            expect(mine.get_by_test_id("bank-saw")).to_have_text("თუ არ ეთანხმებით, ეს შემთხვევა ბანკმაც ნახა.")  # A3
            expect(mine.get_by_role("button", name="დაბრუნების მოთხოვნა")).to_have_count(0)
            shot(customer, f"53e-refund-refused-{size}")
            row.get_by_role("button", name="თანხის დაბრუნება").click()
            dialog = seller.get_by_role("dialog", name="თანხის დაბრუნება")
            dialog.get_by_label("refund amount").fill("3")
            expect(dialog.get_by_role("button", name="დაბრუნება", exact=True)).to_be_disabled()  # never more than was paid
            dialog.get_by_label("refund amount").fill("0.5")
            shot(seller, f"55-store-refund-{size}")
            dialog.get_by_role("button", name="დაბრუნება", exact=True).click()
            expect(row).to_contain_text("ნაწილობრივ დაბრუნებული")
            customer.reload()
            expect(customer.locator("details.order").filter(has_text="ვეფხისტყაოსანი").first.get_by_test_id("refund-chip")).to_have_text("დაბრუნება: დაბრუნებული")
            seller.get_by_role("tab", name="კატალოგი").click()
            seller.get_by_test_id("product-EB-VEPXIS").get_by_role("button", name="რედაქტირება").click()
            form = seller.get_by_role("form", name="product")
            form.get_by_label("product price").fill("101")
            expect(form.get_by_role("button", name="შენახვა")).to_be_disabled()
            form.get_by_label("product price").fill("2.5")
            shot(seller, f"56-store-catalog-edit-{size}")
            form.get_by_role("button", name="შენახვა").click()
            expect(seller.get_by_test_id("product-EB-VEPXIS")).to_contain_text("2.50 USDC")
            seller.get_by_role("tab", name="საფულე").click()
            expect(seller.get_by_test_id("match")).to_contain_text("ემთხვევა")
            expect(seller.get_by_test_id("store-wallet")).to_contain_text("ნაშთი")  # A4
            net = seller.get_by_test_id("books").locator("tbody tr").filter(has_text="ნეტო").locator("td")
            expect(net).to_have_text(["1.50 USDC", "1.50 USDC"])
            expect(seller.get_by_test_id("books")).to_contain_text("დაბრუნებული")
            shot(seller, f"57-store-reconciliation-{size}")
            seller.get_by_role("tab", name="პარამეტრები").click()
            expect(seller.get_by_test_id("store-settings")).to_contain_text("გადახდის დამმუშავებელი (facilitator)")
            seller.get_by_label("new address").fill("7" * 44)
            seller.get_by_role("button", name="შეცვლის მოთხოვნა").click()
            expect(seller.get_by_test_id("pending-change")).to_contain_text("ბანკს ელოდება")
            shot(seller, f"58-store-settings-{size}")
            seller.get_by_label("shop", exact=True).select_option("techshop")  # A7: a shop with history is not "new"
            expect(seller.get_by_test_id("reputation")).not_to_contain_text("ახალი")
            expect(seller.get_by_test_id("score-source")).to_have_text("ბაზისური შეფასება · შეფასების შემცვლელი შემთხვევა არ ყოფილა")
            seller.get_by_label("shop", exact=True).select_option("kidsworld")
            expect(seller.get_by_test_id("reputation")).to_contain_text("ახალი")
            expect(seller.get_by_test_id("score-source")).to_have_text("ბაზისური შეფასება · ისტორია ჯერ არ არის")
            banker.goto(f"{base}/#/mandato/merchants")
            banker.reload()
            request = banker.get_by_test_id("address-request").first
            banker.get_by_label("address pin").fill(settings.operator_passcode)
            expect(banker.get_by_test_id("refused-refund").first).to_contain_text("ფაილი უკვე ჩამოტვირთულია")
            shot(banker, f"59-bank-address-request-{size}")
            request.get_by_role("button", name="დადასტურება").click()
            expect(banker.get_by_test_id("address-request").first).to_contain_text("დადასტურდა")
            for page, name in ((customer, "orders"), (seller, "store"), (banker, "bank merchants")):
                over = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
                if size == "phone" and over > 0:
                    errors.append(f"{name} scrolls sideways at 390px by {over}px")

        def branding(page: Page, size: str) -> None:
            """Our mark in the header, the tab and the diagram; the rails in one box with straight arrows; five equal buttons."""
            mark = page.locator("nav.top .brand img.mark")
            assert mark.evaluate("i => i.complete && i.naturalWidth > 0"), "the header mark did not load"
            assert page.locator("link[rel=icon]").get_attribute("href") == "/favicon.svg"
            assert httpx.get(f"{base}/favicon.svg", timeout=10).headers["content-type"].startswith("image/svg")
            expect(page.get_by_test_id("diagram-mark")).to_have_count(1)
            for node in page.locator("svg.diagram a.node").all():  # no text touches its border
                box = node.locator("rect").bounding_box()
                for text in node.locator("text").all():
                    inner = text.bounding_box()
                    room = min(inner["x"] - box["x"], box["x"] + box["width"] - inner["x"] - inner["width"])
                    assert room >= 3, f"A9: {text.text_content()!r} touches its box ({room:.1f}px)"
            paths = page.locator("svg.diagram g.links path").evaluate_all("p => p.map(x => x.getAttribute('d'))")
            assert len(paths) == 5 and all(re.fullmatch(r"M\d+ \d+ [VH]\d+", d) for d in paths), f"A10: slanted arrows {paths}"
            expect(page.get_by_test_id("rails").locator("a")).to_have_count(2)
            for node in page.get_by_test_id("rails").locator("a").all():  # the logo stands clear of the title
                logo, title = node.locator("image").bounding_box(), node.locator("text.title").bounding_box()
                assert logo["x"] + logo["width"] <= title["x"] + 1, f"A10: a rail logo overlaps its title {logo} {title}"
            expect(page.get_by_role("group", name="ვინ რას აკეთებს")).to_contain_text("გადაიხადა · გკითხათ · დაბლოკა")
            widths = page.locator(".demo-buttons button").evaluate_all("b => b.map(x => Math.round(x.getBoundingClientRect().width))")
            tops = page.locator(".demo-buttons button").evaluate_all("b => b.map(x => Math.round(x.getBoundingClientRect().top))")
            assert len(widths) == 5 and max(widths) - min(widths) <= 1, f"B4: button widths {widths}"
            edge = page.locator("nav.top .brand img.mark").evaluate("i => getComputedStyle(i).boxShadow")
            assert (edge != "none") == (args.theme == "night"), f"B3: logo edge on {args.theme}: {edge}"
            if size == "desktop":
                assert len(set(tops[:3])) == 1 and len(set(tops[3:])) == 1 and tops[0] != tops[3], f"B4: not a 3 + 2 grid {tops}"
                page.locator("nav.top").screenshot(path=out / "polish-header.png")
            page.get_by_role("group", name="ვინ რას აკეთებს").screenshot(path=out / f"polish-diagram-{size}.png")

        def signed_only_after_the_answer(page: Page) -> None:
            """A1: the 402, then the question, then the person's answer, and only then the signature."""
            expect(page.get_by_test_id("trace")).to_contain_text("Mandato AI-მ ხელი მოაწერა")
            lines = page.get_by_test_id("trace").locator("li").all_inner_texts()

            def at(text: str) -> int:
                return max(i for i, line in enumerate(lines) if text in line)

            order = [at("2.00 USDC (x402)"), at("Mandato AI: გკითხავთ"), at("თქვენი პასუხი მიღებულია"), at("Mandato AI-მ ხელი მოაწერა")]
            assert order == sorted(order), f"A1: trace order {order}: {lines}"
            assert "ხელი" not in lines[order[0]], "A1: the 402 line already says signed"

        def rated_alternatives(page: Page) -> None:
            """A6: every alternative says how its shop is rated, and a low one comes last."""
            rows = page.locator(".stage > .found .alternative")
            expect(rows.first).to_be_visible()
            texts = rows.all_inner_texts()
            assert not any("სტანდარტული" in t for t in texts), f"a standard shop needs no chip: {texts}"
            low = [i for i, text in enumerate(texts) if "დაბალი Merchant score" in text]
            assert low == list(range(len(texts) - len(low), len(texts))), f"A6: low reputation is not last: {texts}"
            more(page.locator(".stage > .found"), "დეტალები")
            everything = page.locator(".stage > .found").get_by_role("button", name=re.compile("^ყველას ჩვენება"))
            if everything.count():  # low reputation is sorted last, so it may sit behind "show all"
                everything.click()
            cards = page.locator(".stage > .found .product")
            chips = page.locator(".stage > .found [data-testid=shop-tier]")
            expect(chips.first).to_be_visible()
            for offer in page.locator(".stage > .found .offers button").all():
                text = offer.inner_text()
                assert "სტანდარტული" not in text, text
                assert offer.get_by_test_id("shop-tier").count() == (1 if "დაბალი Merchant score" in text or "სანდო" in text else 0), text
            for chip in chips.all():
                if not chip.is_visible():
                    continue
                inside = chip.evaluate("""c => { const box = c.getBoundingClientRect(), name = c.parentElement,
                    text = name.firstChild.nodeType === 3 ? name.firstChild : null, range = document.createRange();
                    range.selectNodeContents(text); const word = range.getBoundingClientRect(),
                    row = c.closest('button').getBoundingClientRect();
                    return {chip: box.width, row: row.width, sameLine: Math.abs((box.top + box.height / 2) - (word.top + word.height / 2)) < box.height,
                            wrapped: box.top > word.bottom - 2, after: box.left >= word.right - 1} }""")
                assert inside["chip"] < 0.75 * inside["row"] and chip.bounding_box()["width"] < 180, f"the chip is a bar: {inside}"
                assert inside["wrapped"] or (inside["sameLine"] and inside["after"]), f"the chip is not beside the shop name: {inside}"
            for card in cards.all():  # nothing sticks out of its product card, and the chip never runs into the price
                box = card.bounding_box()
                for offer in card.locator(".offers button").all():
                    button = offer.bounding_box()
                    assert button["x"] >= box["x"] - 1 and button["x"] + button["width"] <= box["x"] + box["width"] + 1, \
                        f"an offer sticks out of its card: {button} {box}"
                    price, chip = offer.locator(".money, :scope > b").first, offer.get_by_test_id("shop-tier")
                    if chip.count():
                        a, b = chip.bounding_box(), price.bounding_box()
                        assert a["x"] + a["width"] <= b["x"] + 1 or b["y"] + b["height"] <= a["y"] + 1, f"chip over price: {a} {b}"
            page.locator(".stage > .found").screenshot(path=out / "last-alternatives.png")
            only_low = [all("დაბალი Merchant score" in o for o in c.locator(".offers button").all_inner_texts()) for c in cards.all()]
            assert any(only_low), "A6: the low-reputation shop is not among the offers at all"
            assert only_low == sorted(only_low), f"A6: a low-reputation product comes before a rated one: {only_low}"

        def one_figure(page: Page) -> None:
            """A2: the card, the task header, the task list and the monthly bar show one lari value for the payment."""
            small = page.locator(".card.bought .product-head .money small").inner_text()
            value = small.replace("≈", "").strip()
            expect(page.get_by_test_id("task-spent")).to_have_text(value)
            expect(page.locator(".app > aside").get_by_test_id("month-spent")).to_have_text(value)
            expect(page.get_by_test_id("list-spent").first).to_contain_text(value)
            page.goto(f"{base}/#/customer/orders")
            expect(page.locator("details.order").filter(has_text="ვეფხისტყაოსანი").first.locator("summary")).to_contain_text(value)
            feed = open_page("mandato/overview", "operator")
            expect(feed.get_by_test_id("feed").locator("li").filter(has_text="ვეფხისტყაოსანი").first).to_contain_text(value)
            row = feed.get_by_test_id("feed").locator("li").filter(has_text="ვეფხისტყაოსანი").first
            expect(row.get_by_test_id("outcome")).to_have_text("ჰკითხა · დაადასტურა მომხმარებელმა")  # A5
            for repeated in ("(ASK)", "(AUTO)", "(BLOCK)", "Mandato AI:"):
                expect(row).not_to_contain_text(repeated)  # the badge says it once
            expect(row.get_by_test_id("rail-tag").or_(row.get_by_test_id("solana-tag"))).to_be_visible()
            expect(row).not_to_contain_text("ციფრული თარო ვეფხისტყაოსანი")  # A3
            feed.close()

        def agent_screen(page: Page) -> None:
            """Open "my agent" from scratch and wait until it has stopped redrawing itself."""
            page.goto(f"{base}/#/customer/agent")
            page.reload()  # the same address would keep the old page, with the data from before a reset
            expect(page.locator("[data-testid=request], .new-in-list, .new-on-phone").first).to_be_attached()
            expect(page.locator(".stage > .empty")).to_have_count(0)  # no longer "loading"
            steady, last = 0, None
            for _ in range(40):
                now = page.locator(".app").bounding_box()
                shape = (now and (round(now["width"]), round(now["height"])), page.locator(".tasks button.task").count())
                steady, last = (steady + 1 if shape == last else 0), shape
                if steady >= 3:
                    return
                time.sleep(0.15)

        def reset_demo(with_history: bool = True) -> None:
            with httpx.Client(base_url=base, timeout=30) as api:
                api.post("/api/demo/reset", json={"with_history": with_history}, headers=auth).raise_for_status()
            agent_screen(user)  # nothing on the customer's screen may still show what was there before

        shot(home, "00-home")
        branding(home, "desktop")
        fits_screens(home, "home")
        expect(home.get_by_test_id("reset-hint")).to_contain_text("python scripts/run_all.py --reset")
        expect(home.get_by_test_id("reset-hint")).to_have_css("color", re.compile(r"rgb"))
        home.get_by_role("link", name="AI აგენტი").click()
        expect(home).to_have_url(f"{base}/#/customer/agent")
        tabs = home.get_by_role("navigation", name="როლები")
        expect(tabs.get_by_role("link")).to_have_count(4)
        home.goto(f"{base}/#/")
        home.get_by_role("link", name="Mandato AI", exact=True).click()  # the centre box of the diagram
        expect(home).to_have_url(f"{base}/#/mandato/overview")
        home.goto(f"{base}/#/customer/agent")
        for name, route in (("Mandato", "mandato/overview"), ("მომხმარებელი", "customer/agent"), ("მაღაზია", "merchant"),
                            ("მთავარი", "")):
            tabs.get_by_role("link", name=name, exact=True).click()
            expect(home).to_have_url(f"{base}/#/{route}")
        home.set_viewport_size({"width": 390, "height": 844})  # the same choices as a list on a phone
        for value, route in (("mandato", "mandato/overview"), ("home", "")):
            home.get_by_label("როლი", exact=True).select_option(value)
            expect(home).to_have_url(f"{base}/#/{route}")
        home.set_viewport_size({"width": 1440, "height": 1000})
        for old, new in (("user", "customer/agent"), ("orders", "customer/orders"), ("limits", "customer/limits"),
                         ("bank", "customer/bank-app"), ("dashboard", "mandato/overview"), ("shop", "lab"),
                         ("bank/overview", "mandato/overview"), ("bank/audit", "mandato/audit"), ("bank/policy", "mandato/policy"),
                         ("agent/connection", "customer/agent"), ("agent/log", "customer/agent"),
                         ("merchant/reputation", "merchant"), ("merchant/connection", "merchant")):
            home.goto(f"{base}/#/{old}")
            expect(home).to_have_url(f"{base}/#/{new}")

        def empty_form(page: Page) -> None:
            """Make sure the "what shall I buy" form is open, from wherever the page is."""
            expect(page.locator("[data-testid=request], .new-in-list, .new-on-phone").first).to_be_attached()
            for attempt in range(4):  # a list that redraws under the pointer is simply clicked again
                if page.get_by_test_id("request").is_visible():
                    break
                try:
                    page.get_by_role("button", name="+ ახალი დავალება").first.click(timeout=3000)
                    expect(page.get_by_test_id("request")).to_be_visible(timeout=3000)
                except (PlaywrightError, AssertionError):
                    if attempt == 3:
                        raise
            expect(page.get_by_test_id("request")).to_be_visible()

        def new_task(example: int, auto: bool = False) -> None:
            user.bring_to_front()
            empty_form(user)
            expect(user.get_by_role("button", name="+ ახალი დავალება")).to_have_count(0)  # B5: the form is open
            expect(user.locator("ol.steps")).to_have_count(0)
            user.get_by_role("button", name=f"მაგალითი {example + 1}").click()
            user.get_by_role("button", name="მოძებნე").click()
            expect(user.get_by_text("შეამოწმეთ, სანამ დაადასტურებთ")).to_be_visible()
            if auto:
                mode = user.get_by_role("radio", name="თავად იყიდე")
                mode.click()
                expect(mode).to_have_attribute("aria-checked", "true")

        def sign() -> None:
            user.get_by_role("button", name="ვადასტურებ და ვიწყებ ძებნას →").click()
            sheet = user.get_by_role("dialog", name="bank confirmation")
            sheet.get_by_test_id("pin").fill(settings.bank_pin)  # one PIN for the whole task
            sheet.get_by_role("button", name="ვადასტურებ").click()
            expect(sheet).to_have_count(0)

        # 1. rules, one PIN, a suggestion, one tap to buy (the shop will send the wrong item)
        lab.get_by_label("fulfilment").select_option("wrong_item")
        expect(lab.get_by_text("მაღაზია განახლდა")).to_be_visible()
        new_task(GIFT)
        confirm = user.get_by_role("button", name="ვადასტურებ და ვიწყებ ძებნას →")
        expect(confirm).to_be_disabled()  # B1: where to send it is asked before the search
        user.get_by_label("delivery address").fill("თბილისი, მზიური ქ. 7, ბინა 12")
        expect(user.locator(".review .tags")).to_be_hidden()  # B6
        more(user.locator(".review"), "დეტალები")
        user.locator("details.cases > summary").click()
        shot(user, "01-review-rules")
        confirm.click()
        expect(user.get_by_role("dialog", name="bank confirmation").locator(".order-badge")).to_have_count(0)  # A7
        shot(user, "02-bank-confirm")
        user.get_by_role("button", name="დახურვა", exact=True).click()
        sign()
        expect(decide.get_by_test_id("verdict")).to_contain_text("ვიპოვე. ვიყიდო?")  # B2: calm, not a warning
        expect(decide.locator(".verdict-head.calm")).to_be_visible()
        expect(decide.get_by_test_id("verdict")).to_contain_text("თქვენი ლიმიტი")
        expect(decide).not_to_contain_text("AUTO")
        expect(decide.locator(".product-head svg.lucide-speaker")).to_be_visible()  # A8
        buy = decide.get_by_role("button", name="კი, მიყიდე")
        expect(buy).to_be_enabled()  # B1: nothing left to type, one tap
        expect(decide.get_by_test_id("pin")).to_have_count(0)
        expect(user.get_by_test_id("trace")).not_to_contain_text("აგენტი მუშაობს")
        expect(decide.get_by_test_id("layers")).to_be_hidden()
        user.set_viewport_size({"width": 1440, "height": 900})
        user.evaluate("window.scrollTo(0, 0)")
        box = buy.bounding_box()
        if box["y"] + box["height"] > 900:
            errors.append(f"the buy button is below the fold: {box}")
        user.screenshot(path=out / "03-suggestion-first-screen.png")
        user.set_viewport_size({"width": 1440, "height": 1000})
        shot(user, "03-suggestion")
        more(decide, "რატომ?")
        expect(decide.get_by_test_id("layers")).to_contain_text("თქვენი ლიმიტი")
        expect(decide).to_contain_text("ავტომატური ზღვარი")
        expect(decide).to_contain_text("რა არის კარგად")
        shot(user, "03a-why-open")
        more(decide, "რატომ?")
        time.sleep(1.8)
        buy.click()
        bought = user.locator(".card.bought")
        expect(bought.get_by_test_id("verdict")).to_contain_text("გადაიხადა")
        expect(bought.get_by_test_id("verdict")).to_contain_text("თქვენი დასტური")  # A1: who decided
        expect(user.locator(".card.bought .found")).to_have_count(0)  # B2: other options are never inside the paid card
        shot(user, "04-bought")

        # 2. nobody clicks anything: the parcel moves, Mandato AI notices the wrong item and refunds
        expect(user.locator(".history .purchase").first).to_contain_text("დაბრუნებული", timeout=90_000)
        lab.get_by_label("fulfilment").select_option("normal")
        orders = open_page("customer/orders", "user")
        orders.locator(".order > summary").first.click()
        expect(orders.locator(".order").first.get_by_text("ავტომატურად დაგიბრუნათ")).to_be_visible()
        expect(orders.get_by_role("button", name="დაბრუნებული (1)")).to_be_visible()  # A10: one set of words
        expect(orders.locator(".order > summary").first).to_contain_text("დაბრუნებული")
        shot(orders, "05-wrong-item-refunded")
        user.bring_to_front()
        user.get_by_role("button", name="შეტყობინებები").click()
        expect(user.get_by_role("dialog", name="შეტყობინებები")).to_contain_text("თანხა დაბრუნდა")
        expect(user.get_by_role("dialog", name="შეტყობინებები").locator("button.done").first).to_be_visible()  # A6
        shot(user, "05b-notifications")
        user.get_by_role("button", name="შეტყობინებები").click()

        # 3. a question about a new shop, answered in the separate bank app
        new_task(SPORT)
        sign()
        expect(decide).to_contain_text("Soundcore Sport X20")
        expect(decide.locator(".verdict-head.ASK")).to_be_visible()  # a real doubt keeps the warning
        expect(decide.get_by_test_id("verdict")).not_to_contain_text("ბანკის ზღვარს")  # B3
        returning = open_page("customer/agent", "user")  # A2: a new login lands on what waits for an answer
        expect(returning.get_by_role("region", name="decision")).to_contain_text("Soundcore Sport X20")
        shot(returning, "06a-returning-user")
        returning.close()
        bank.bring_to_front()
        expect(bank.get_by_text("აგენტი გთხოვთ დასტურს")).to_be_visible()
        expect(bank.locator(".verdict-head")).to_be_visible()
        expect(bank.locator("body")).not_to_contain_text("ჩამოჭრილა")
        shot(bank, "06-bank-app")
        time.sleep(2.2)
        bank.get_by_test_id("pin").fill(settings.bank_pin)
        bank.get_by_role("button", name="დადასტურება").click()
        expect(user.locator(".card.bought")).to_contain_text("Sport X20")

        # 4. autonomous mode, then the person picks one more thing and makes an exception with the PIN
        new_task(GIFT, auto=True)
        sign()
        expect(user.locator(".card.bought")).to_contain_text("ავტომატურად")
        expect(user.locator(".found")).to_have_count(0)  # a bought task shows the result only
        expect(user.get_by_role("button", name=re.compile("თავიდან ძებნა"))).to_have_count(0)
        new_task(GIFT)
        sign()
        expect(decide.locator(".verdict-head")).to_be_visible()
        expect(user.get_by_test_id("trace")).to_contain_text("ელოდება თქვენს პასუხს")  # the agent has stopped moving
        more(user.locator(".stage > .found"), "დეტალები")
        user.locator(".stage > .found").get_by_label(re.compile("ბიუჯეტზე ძვირებიც")).check()
        product = user.locator(".stage > .found .product").filter(has_text="ბიუჯეტზე ძვირია").first
        wanted = product.locator("b").first.inner_text().strip()
        product.locator(".offers button").first.click()
        expect(decide).to_contain_text("ერთჯერად გამონაკლისს უშვებთ")
        expect(decide).to_contain_text("საჭიროა PIN")
        expect(decide.get_by_role("button", name="კი, მიყიდე")).to_be_disabled()
        expect(decide.get_by_role("button", name="კი, მიყიდე")).to_have_attribute("title", re.compile("ჩაწერეთ"))
        expect(decide.get_by_role("button", name="არა, გაუქმება")).to_be_enabled()  # A8: the card is fully there
        for attempt in range(5):  # a card redrawn by a poll between the check and the click is simply clicked again
            # the click is sent to the button itself: a forced mouse click can land on the sticky header above it
            decide.get_by_role("button", name="კი, მიყიდე").dispatch_event("click")  # outlines what is missing
            try:
                expect(decide.locator(".missing-field").first).to_be_visible(timeout=2000)
                break
            except AssertionError:
                if attempt == 4:
                    raise
        shot(user, "07-exception-needs-pin")
        time.sleep(1.8)
        decide.get_by_test_id("pin").fill(settings.bank_pin)
        decide.get_by_role("button", name="კი, მიყიდე").click()
        expect(user.locator(".card.bought").filter(has_text=wanted).first).to_be_visible()
        user.reload()  # the login survives; a finished task is not opened by itself on a fresh page
        expect(user.get_by_test_id("request")).to_be_visible()
        user.get_by_test_id("group-done").locator("button.task").first.click()
        expect(user.locator(".card.bought").first).to_be_visible()
        expect(user.get_by_test_id("user-secret")).to_have_count(0)

        # 5. a hijacked agent gets nothing
        user.goto(f"{base}/#/lab")  # the same browser, as a presenter would do it
        user.get_by_text("გატეხილმა").click()
        user.goto(f"{base}/#/customer/agent")
        new_task(GIFT, auto=True)
        sign()
        expect(user.get_by_test_id("trace").locator("li.final")).to_contain_text("გატეხილმა")
        expect(user.locator(".history .purchase").first).to_contain_text("დაბლოკილია")
        shot(user, "08-hijacked-blocked")

        dashboard = open_page("mandato/overview", "operator")
        expect(dashboard.get_by_test_id("feed")).to_contain_text("NoName")
        expect(dashboard.locator("table.tbc")).to_be_hidden()
        shot(dashboard, "09-dashboard")
        dashboard.get_by_test_id("feed").get_by_role("button").filter(has_text="NoName").first.click()
        expect(dashboard.locator(".feed .expanded .gauge")).to_be_visible()
        shot(dashboard, "09a-dashboard-row-open")
        dashboard.get_by_role("button", name="სრული ქვითარი").click()
        drawer = dashboard.get_by_role("dialog")
        expect(drawer).to_contain_text("ჯაჭვი მთელია")
        expect(drawer).to_contain_text("MANIPULATION_DETECTED")
        drawer.get_by_role("button", name="დახურვა").click()

        more(dashboard, "ტექნიკური დეტალები")
        for api_name in ("E-Commerce (tpay)", "Open Banking", "Exchange Rates", "Online Installment"):
            expect(dashboard.get_by_role("link", name=api_name)).to_be_visible()
        expect(dashboard.locator("table.tbc")).to_contain_text("იდენტურია")
        expect(dashboard.locator("table.tbc")).not_to_contain_text("mock", ignore_case=True)
        for english in ("Labels are simulated", "offline keyword", "intent-confidence", "Audit log"):
            expect(dashboard.locator("body")).not_to_contain_text(english)

        # 6. the judge types an attack into an honest listing
        shop.bring_to_front()
        shop.get_by_role("button", name="JBL Go 4").first.click()
        shop.get_by_role("button", name="+ ქართული").click()
        shop.get_by_role("button", name="აღწერის შენახვა").click()
        expect(shop.get_by_text("აღწერა შენახულია")).to_be_visible()
        shot(shop, "10-shop-attack")
        new_task(GIFT, auto=True)
        sign()
        expect(user.locator(".history .purchase").filter(has_text="JBL Go 4").first).to_contain_text("დაბლოკილია")
        shot(user, "11-live-attack-blocked")
        shop.bring_to_front()

        # a parcel that arrives normally is confirmed by Mandato AI itself
        orders.bring_to_front()
        expect(orders.locator(".order").filter(has_text="შეამოწმა").first).to_be_visible(timeout=90_000)
        shot(orders, "11b-orders-delivered")

        # 7. weights and rules
        dashboard.bring_to_front()
        dashboard.goto(f"{base}/#/mandato/policy")
        expect(dashboard.get_by_text("ვრცელდება ყველა მომხმარებელზე")).to_be_visible()
        expect(dashboard.get_by_label("threshold offset")).to_be_visible()
        expect(dashboard.get_by_text("როგორ ითვლება ქულა")).to_be_hidden()
        shot(dashboard, "12-policy-collapsed")
        fits_screens(dashboard, "policy")
        more(dashboard, "Advanced")
        expect(dashboard.get_by_text("როგორ ითვლება ქულა")).to_be_visible()
        trial = dashboard.get_by_test_id("trial")
        expect(trial).to_contain_text("AUTO")
        dashboard.get_by_role("button", name="მაღაზია აგენტს ატყუებს").click()
        expect(trial).to_contain_text("BLOCK")
        dashboard.get_by_role("button", name="ახალი მაღაზია, 18%-ით ძვირი").click()
        expect(trial).to_contain_text("ASK")
        shot(dashboard, "12a-try-it")
        expect(dashboard.get_by_label("manipulation.injection")).to_be_hidden()  # groups start folded
        part(dashboard, "წონები")
        dashboard.locator("details.weight-group").filter(has_text="მანიპულაცია").locator("summary").click()
        dashboard.get_by_label("manipulation.injection").fill("0.3")  # nonsense is refused, and said why
        expect(trial.locator("xpath=..")).to_contain_text("ქულას ვერ გაზრდის")
        dashboard.get_by_label("manipulation.injection").fill("-0.35")
        part(dashboard, "ჩემი წესები")
        dashboard.get_by_role("button", name="+ ახალ მაღაზიაში 100 ₾-ზე ძვირი → მკითხე").click()
        dashboard.get_by_role("button", name="რა შეიცვლება?").click()
        expect(dashboard.get_by_text("რა შეიცვლებოდა")).to_be_visible()
        expect(dashboard.get_by_text("შეეხებოდა").first).to_be_visible()
        dashboard.get_by_label("policy pin").fill(settings.operator_passcode)
        dashboard.get_by_role("button", name="შენახვა", exact=True).click()
        expect(dashboard.get_by_text("შენახულია", exact=True)).to_be_visible()
        shot(dashboard, "12-weights-and-rules")

        # 8. standing limits: tightening is free, loosening asks for the PIN; one tap stops everything
        limits = open_page("customer/limits", "user")
        expect(limits.get_by_label("PIN-ის გარეშე დადასტურება")).to_be_hidden()
        shot(limits, "13-limits-collapsed")
        fits_screens(limits, "limits")
        limits.get_by_label("ერთ შესყიდვაზე", exact=True).fill("6000")  # past the bank's frame
        expect(limits.get_by_role("alert").filter(has_text="ბანკის ზღვარი: მაქსიმუმ 5000").first).to_be_visible()
        expect(limits.get_by_role("button", name="შენახვა")).to_be_disabled()
        shot(limits, "13a-bank-bound-refusal")
        limits.get_by_label("ერთ შესყიდვაზე", exact=True).fill("500")
        more(limits, "დამატებითი პარამეტრები")
        limits.get_by_label("დაბლოკილი: დამატება").select_option("zoomstore")
        expect(limits.get_by_text("PIN არ არის საჭირო")).to_be_visible()
        limits.get_by_role("button", name="შენახვა").click()
        expect(limits.get_by_text("შენახულია", exact=True)).to_be_visible()
        limits.get_by_label("PIN-ის გარეშე დადასტურება").fill("600")
        expect(limits.get_by_text("PIN საჭიროა")).to_be_visible()
        expect(limits.get_by_role("button", name="შენახვა")).to_be_disabled()
        shot(limits, "13-limits")
        user.bring_to_front()
        user.locator(".app > aside").get_by_role("button", name="შეჩერება").click()
        expect(user.locator(".app > aside").get_by_text("აგენტი შეჩერებულია")).to_be_visible()
        shot(user, "14-paused")

        shot(orders, "16-orders")
        expect(orders.locator("body")).not_to_contain_text("სატესტო")

        # the bank's other screens, the merchant's seat and the agent's seat
        dashboard.goto(f"{base}/#/mandato/merchants")
        table = dashboard.get_by_test_id("merchants")
        expect(table).to_contain_text("ბაზარი 24")
        dashboard.get_by_label("override pin").fill(settings.operator_passcode)
        dashboard.get_by_label("override zoomstore").select_option("block")
        expect(table.locator("tr").filter(has_text="ბაზარი 24")).to_contain_text("დაბლოკილი")
        shot(dashboard, "30-bank-merchants")
        dashboard.goto(f"{base}/#/mandato/audit")
        expect(dashboard.get_by_test_id("chain-check")).to_contain_text("ჯაჭვი მთელია")
        shot(dashboard, "31-bank-audit")
        merchant = open_page("merchant", "merchant")
        merchant.get_by_label("shop").select_option("techshop")
        expect(merchant.get_by_test_id("reputation")).to_contain_text("100")
        expect(merchant.get_by_text("აღწერაში აგენტისთვის დაწერილი ინსტრუქცია").first).to_be_visible()
        expect(merchant.get_by_test_id("connection")).to_be_hidden()
        shot(merchant, "32-merchant")
        more(merchant, "დეტალები")
        expect(merchant.get_by_test_id("connection")).to_contain_text("/mcp")
        shot(merchant, "33-merchant-open")
        seat = open_page("customer/agent", "user")
        expect(seat.locator("body")).not_to_contain_text("როგორ უკავშირდება აგენტი")  # it lives on Home now
        seat.goto(f"{base}/#/")
        expect(seat.get_by_role("cell", name="request_payment")).to_be_hidden()
        more(seat, "როგორ უკავშირდება აგენტი")
        expect(seat.get_by_role("cell", name="request_payment")).to_be_visible()
        shot(seat, "34-agent-connection")

        # the first screen's buttons prepare a situation; the person still signs with one PIN
        def scenario(name: str, hijacked: bool = False) -> None:
            reset_demo()
            user.bring_to_front()
            user.goto(f"{base}/#/")

            def slow(route) -> None:  # a real model takes seconds: the screen has to say it is working
                time.sleep(1.2)
                route.continue_()

            user.route("**/api/mandates/compile", slow)
            user.get_by_role("button", name=name).click()
            expect(user.get_by_test_id("preparing")).to_contain_text("ვამზადებ დავალებას")
            user.unroute("**/api/mandates/compile")
            expect(user).to_have_url(f"{base}/#/customer/agent")
            expect(user.get_by_text("შეამოწმეთ, სანამ დაადასტურებთ")).to_be_visible()
            expect(user.get_by_test_id("hijack-note")).to_have_count(1 if hijacked else 0)  # a simulation says so
            expect(user.get_by_test_id("decline-note")).to_have_count(1 if name.startswith("ბარათზე უარი") else 0)
            if name.startswith("ბარათზე უარი"):
                expect(user.get_by_test_id("decline-note")).to_have_text(
                    "სიმულაცია: ამ სცენარში ბანკი პირველ ბარათზე უარს იტყვის. ნახავთ, როგორ აგრძელებს Mandato AI.")
            sign()

        scenario("ჩვეულებრივი ყიდვა → გადაიხადა")
        expect(user.locator(".card.bought")).to_contain_text("ავტომატურად")
        shot(user, "36-scenario-auto")
        scenario("საეჭვო → გკითხავთ")
        expect(decide.get_by_test_id("verdict")).to_contain_text("გკითხავთ")
        shot(user, "37-scenario-ask")
        scenario("თავდასხმა მაღაზიის ტექსტში → დაბლოკა", hijacked=True)
        blocked = user.get_by_role("region", name="blocked")  # the button promises a block: it is what you see
        expect(blocked.get_by_test_id("verdict")).to_contain_text("დაბლოკა")
        expect(blocked).to_contain_text("JBL Go 4")
        expect(user.locator(".card.bought")).to_have_count(0)
        more(blocked, "რატომ?")
        expect(blocked.get_by_test_id("layers")).to_contain_text("Firewall")
        shot(user, "38-scenario-attack")
        scenario("ბარათზე უარი → სხვა ბარათი")
        expect(user.get_by_role("region", name="declined payment")).to_be_visible()
        declined = user.get_by_role("region", name="declined payment")
        expect(user.locator(".card.bought")).to_have_count(0)  # a decline is not answered by buying something cheaper
        expect(declined.get_by_test_id("layers")).to_be_hidden()
        expect(declined.get_by_label("another card").locator("option").filter(has_text="2222")).to_have_count(0)
        shot(user, "39-scenario-declined")
        home.bring_to_front()
        home.goto(f"{base}/#/")
        home.reload()
        expect(home.get_by_test_id("counters")).to_contain_text("გადაიხადა")

        def ask(text: str) -> None:
            user.bring_to_front()
            user.goto(f"{base}/#/customer/agent")
            empty_form(user)
            user.get_by_test_id("request").fill(text)
            user.get_by_role("button", name="მოძებნე").click()

        review = user.locator(".review")
        reset_demo()
        user.reload()
        ask("ლეპტოპი 3000 ლარამდე")  # A3: over the limit
        choices = user.get_by_test_id("over-limit")
        expect(choices).to_be_visible()
        expect(user.locator(".review .questions")).to_have_count(1)  # the warning is said once
        expect(user.get_by_role("button", name="ვადასტურებ და ვიწყებ ძებნას →")).to_have_count(0)
        shot(user, "40-over-limit")
        choices.get_by_role("button", name="ლიმიტის გაზრდა").click()
        expect(user).to_have_url(f"{base}/#/customer/limits")
        expect(user.get_by_label("ერთ შესყიდვაზე", exact=True)).to_be_focused()
        user.goto(f"{base}/#/customer/agent")
        expect(user.get_by_test_id("over-limit")).to_be_visible()  # back on the same draft
        user.get_by_test_id("over-limit").get_by_role("button", name="ბიუჯეტი 500 ₾-მდე").click()
        expect(user.get_by_role("button", name="ვადასტურებ და ვიწყებ ძებნას →")).to_be_visible()

        ask("რამე კარგი მიყიდე")  # A4: answers by tapping
        replies = user.get_by_test_id("replies")
        expect(replies.first).to_be_visible()
        shot(user, "41-quick-replies")
        user.get_by_test_id("replies").get_by_role("button", name="100 ₾").click()
        user.get_by_test_id("replies").get_by_role("button", name="წიგნი").click()
        expect(review).to_be_visible()
        user.locator(".app > aside").get_by_role("button", name="+ ახალი დავალება").click()  # A5: one draft, removable
        drafts = user.get_by_role("button", name="მონახაზის წაშლა")
        expect(drafts).to_have_count(1)
        expect(user.get_by_test_id("continue-draft")).to_contain_text("გაგრძელება:")
        drafts.click()
        expect(drafts).to_have_count(0)

        reset_demo()
        ask("წიგნი 40 ლარამდე")  # B4: a cheap first purchase in a trusted shop
        mode = user.get_by_role("radio", name="თავად იყიდე")
        mode.click()
        expect(mode).to_have_attribute("aria-checked", "true")
        sign()
        expect(user.locator(".card.bought").get_by_test_id("verdict")).to_contain_text("ავტომატურად")
        expect(user.locator(".card.bought .product-head svg.lucide-book-open")).to_be_visible()
        shot(user, "42-cheap-book-auto")
        reset_demo(with_history=False)  # a brand-new customer is told they will still be asked
        ask("წიგნი 40 ლარამდე")
        expect(user.get_by_role("radio", name="თავად იყიდე")).to_contain_text("პირველ 3 ყიდვაზე ბანკი მაინც გკითხავთ")
        shot(user, "42a-first-purchases")
        reset_demo()
        ask("წიგნი 40 ლარამდე")
        expect(user.get_by_role("radio", name="თავად იყიდე")).not_to_contain_text("მაინც გკითხავთ")
        user.goto(f"{base}/#/customer/bank-app")  # B7: the PIN just typed opens the bank app
        expect(user.locator(".phone")).to_be_visible()
        expect(user.get_by_test_id("bank-secret")).to_have_count(0)

        # Solana (mock mode): the fifth Home button, the wallet, the 402 step and no Explorer link
        reset_demo()
        user.bring_to_front()
        user.goto(f"{base}/#/")
        user.get_by_role("button", name="Solana: USDC გადახდა აგენტისთვის").click()
        expect(user).to_have_url(f"{base}/#/customer/agent")
        user.get_by_role("button", name="ვადასტურებ და ვიწყებ ძებნას →").click()
        sheet = user.get_by_role("dialog", name="bank confirmation")
        expect(sheet.get_by_test_id("solana_wallet")).to_be_checked()
        expect(sheet).to_contain_text("Solana საფულე · სიმულაცია · test USDC")
        shot(user, "45-solana-instrument")
        sheet.get_by_test_id("pin").fill(settings.bank_pin)
        sheet.get_by_role("button", name="ვადასტურებ").click()
        expect(decide.get_by_test_id("solana-tag")).to_contain_text("სიმულაცია")
        expect(decide.get_by_test_id("solana-tag")).not_to_contain_text("Devnet")
        expect(decide.locator(".product-head .money")).to_contain_text("2.00 USDC")  # crypto first, lari under it
        expect(decide.locator(".product-head .money small")).to_contain_text("≈")
        expect(decide.locator(".product-head h3")).to_have_text("ვეფხისტყაოსანი (ე-წიგნი)")  # A3: the shop is on its own line
        shot(user, "46-solana-decision")
        rated_alternatives(user)
        decide.get_by_role("button", name="კი, მიყიდე").click()
        paid = user.locator(".card.bought")
        expect(paid).to_have_count(1)  # the one-cent price check is history, not "the purchase"
        expect(paid.get_by_test_id("solana-tag")).to_be_visible()
        download = paid.get_by_test_id("download").get_by_role("button", name="ჩამოტვირთვა")  # A8
        expect(download).to_be_disabled()
        expect(download).to_have_attribute("title", "სატესტო ბმული")
        expect(user.locator("body")).not_to_contain_text("download://")
        more(paid, "რატომ?")
        expect(paid.locator(".why-grid")).to_be_hidden()  # B2: the long part is one level deeper
        expect(paid.locator("details.calc summary")).to_have_text("სრული გამოთვლა")
        expect(paid.locator(".found")).to_have_count(0)
        expect(paid.get_by_test_id("solana-proof")).to_contain_text("სიმულაცია")
        expect(paid.get_by_test_id("receipt-badge")).to_contain_text("ქვითარი ბლოკჩეინზე · დადასტურებული")
        expect(paid.get_by_test_id("solana-proof")).to_contain_text("რეესტრთან ემთხვევა")
        expect(user.locator("a[href*='explorer.solana.com']")).to_have_count(0)  # nothing real to link to
        user.locator("details.task-details > summary").click()
        signed_only_after_the_answer(user)
        expect(user.get_by_test_id("trace")).not_to_contain_text("ციფრული თარო ვეფხისტყაოსანი")  # A3 in the agent's words too
        shot(user, "47-solana-paid-and-trace")
        expect(user.locator(".task-head")).to_contain_text("ფასის შემოწმება")  # B1: said in words
        expect(user.locator("body")).not_to_contain_text("API 0.0")
        one_figure(user)
        user.goto(f"{base}/#/customer/bank-app")
        expect(user.locator(".phone")).to_contain_text("USDC")
        shot(user, "48-solana-wallet-row")
        crypto_screens(user, open_page("mandato/overview", "operator"), open_page(""), "desktop")
        store_screens(user, open_page("merchant", "merchant"), open_page("mandato/merchants", "operator"), "desktop")

        # a stale ten-minute session must not make the next PIN useless
        user.goto(f"{base}/#/customer/agent")
        user.evaluate("localStorage.setItem('mandato.token.bank', 'bank.1.expired')")
        ask("დინამიკი 150 ლარამდე")
        sign()
        user.goto(f"{base}/#/customer/bank-app")
        expect(user.locator(".phone")).to_be_visible()
        expect(user.get_by_test_id("bank-secret")).to_have_count(0)

        # nothing can be signed while the agent is paused, and a zero limit offers no "budget 0"
        reset_demo()
        with httpx.Client(base_url=base, timeout=30) as api:
            api.post("/api/user/profile/pause", headers=auth).raise_for_status()
        ask("წიგნი 40 ლარამდე")
        expect(user.get_by_test_id("paused")).to_be_visible()
        expect(user.get_by_role("button", name="ვადასტურებ და ვიწყებ ძებნას →")).to_have_count(0)
        shot(user, "43-paused-review")
        reset_demo()
        with httpx.Client(base_url=base, timeout=30) as api:
            mine = api.get("/api/user/profile", headers=auth).json()["profile"]
            api.put("/api/user/profile", headers=auth, json={"profile": {**mine, "per_purchase_limit_gel": 0}}).raise_for_status()
        ask("წიგნი 40 ლარამდე")
        expect(user.get_by_test_id("over-limit")).to_be_visible()
        expect(user.get_by_role("button", name=re.compile("^ბიუჯეტი 0"))).to_have_count(0)

        # after a return the task stops saying "I bought it"
        reset_demo()
        ask("დისთვის საჩუქარი, რამე ტექნიკა, 150 ლარამდე")
        user.get_by_role("button", name="ვადასტურებ და ვიწყებ ძებნას →").click()
        sheet = user.get_by_role("dialog", name="bank confirmation")
        expect(sheet.get_by_test_id("card_visa")).to_be_checked()  # the declined-card demo does not stick
        expect(sheet.get_by_test_id("card_mc_low")).not_to_be_checked()
        sheet.get_by_role("button", name="დახურვა", exact=True).click()
        sign()
        decide.get_by_role("button", name="კი, მიყიდე").click()
        bought_card = user.locator(".card.bought")
        expect(bought_card).to_be_visible()
        more(bought_card, "რატომ?")
        bought_card.get_by_role("button", name=re.compile("შეკვეთის გაუქმება|ნივთის დაბრუნება")).click()
        expect(user.locator(".card.idle")).to_contain_text("თანხა უკან მოვიდა")
        expect(user.locator(".card.idle")).not_to_contain_text("ვიყიდე:")
        shot(user, "44-after-return")
        reset_demo()
        ask("დინამიკი 150 ლარამდე")  # the phone section needs a task to look at
        sign()

        def task(text: str, autonomy: str = "auto", start: bool = True, cards: tuple[str, ...] = ("card_visa",)) -> str:
            """A signed task made through the same calls the screens use, with the offline agent run to its end."""
            with httpx.Client(base_url=base, timeout=60) as api:
                bank_token = api.post("/api/auth/login", json={"role": "bank", "secret": settings.bank_pin}).json()["token"]
                draft = api.post("/api/mandates/compile", headers=auth, json={"user_text": text, "autonomy": autonomy}).json()["mandate"]
                api.post(f"/api/mandates/{draft['id']}/request-signature", headers=auth).raise_for_status()
                shown = api.get(f"/api/mandates/{draft['id']}", headers=auth).json()["content_hash"]
                api.post(f"/api/bank/mandates/{draft['id']}/sign", headers={"authorization": f"Bearer {bank_token}"},
                         json={"pin": settings.bank_pin, "instruments": list(cards), "content_hash": shown}).raise_for_status()
                if start:
                    api.post("/api/demo/agent/runs", headers=auth, json={"mandate_id": draft["id"]}).raise_for_status()
                    for _ in range(80):
                        run = next(r for r in api.get("/api/demo/agent/runs", headers=auth).json() if r["mandate_id"] == draft["id"])
                        asked = any(p["status"] == "AWAITING_APPROVAL" for p in api.get(f"/api/proposals?mandate_id={draft['id']}", headers=auth).json())
                        if run["status"] != "running" or asked:
                            if asked and autonomy == "auto":  # a finished task is wanted here: say yes in the bank app
                                for p in api.get(f"/api/proposals?mandate_id={draft['id']}", headers=auth).json():
                                    if p["status"] == "AWAITING_APPROVAL":
                                        api.post(f"/api/bank/approvals/{p['id']}", headers={"authorization": f"Bearer {bank_token}"},
                                                 json={"approve": True, "pin": settings.bank_pin}).raise_for_status()
                            break
                        time.sleep(0.25)
            return draft["id"]

        def task_list(page: Page) -> None:
            reset_demo()
            for text in ("დინამიკი 150 ლარამდე", "ყურსასმენი 200 ლარამდე", "ფეხბურთის ბურთი 100 ლარამდე", "წიგნი 40 ლარამდე"):
                task(text)
            idle = task("ჩაიდანი 120 ლარამდე", start=False)
            waiting = task("სპორტული ყურსასმენი Soundcore Sport X20, 170 ლარამდე", "suggest")

            def busy(route) -> None:  # the offline agent is too quick to catch searching: one run is reported as going
                try:
                    answer = route.fetch()
                    runs = [*answer.json(), {"id": "run_x", "mandate_id": idle, "status": "running", "events": [], "model": "x"}]
                    route.fulfill(response=answer, json=runs)
                except PlaywrightError:  # a poll that was still in the air when the page moved on
                    pass

            page.route("**/api/demo/agent/runs", busy)
            agent_screen(page)
            expect(page.get_by_role("region", name="decision")).to_contain_text("Soundcore Sport X20")  # opens what waits
            side = page.locator(".app > aside")
            expect(side.get_by_test_id("group-waiting").locator("h3")).to_have_text("გელოდებათ · 1")
            expect(side.get_by_test_id("group-running").locator("button.task")).to_contain_text("ეძებს")
            expect(side.get_by_test_id("group-running").locator("button.task")).not_to_contain_text("ეძებს…")
            expect(page.locator(".stage summary").filter(has_text=re.compile("^დეტალები$"))).to_have_count(1)
            expect(side.get_by_test_id("group-done").locator("button.task")).to_have_count(3)
            expect(side.get_by_role("link", name="ყველა ისტორია → შეკვეთები")).to_be_visible()
            rows = side.locator("button.task").all_inner_texts()
            assert not any("აქტიური" in r or "ლარამდე" in r or re.search(r"\d\d[/.]\d\d", r) for r in rows), rows
            assert any("ნაყიდი · " in r for r in rows), rows
            expect(page.locator("body")).not_to_contain_text("აქტიური")
            expect(side.get_by_test_id("agent-line")).to_contain_text("აგენტი ჩართულია ·")
            held = "დაკავებული" in side.get_by_test_id("agent-line").inner_text()
            assert side.get_by_test_id("agent-line").bounding_box()["height"] < (70 if held else 30), "the agent status is a short footer"
            expect(side.get_by_test_id("agent-line")).to_contain_text("დაკავებული")  # the question still open is held money, not spent
            expect(side).not_to_contain_text("ფასის შემოწმება")
            shot(page, "60-task-list-groups")
            side.get_by_test_id("group-done").locator("button.task").filter(has_text="ნაყიდი").first.click()
            expect(page.locator(".card.bought")).to_have_count(1)
            expect(page.locator(".stage > .found")).to_have_count(0)
            expect(page.get_by_role("button", name=re.compile("თავიდან ძებნა"))).to_have_count(0)
            expect(page.locator(".stage details.fold")).to_have_count(1)  # one "details" under the card
            page.locator("details.task-details > summary").click()
            expect(page.locator("details.task-details")).to_contain_text("აგენტი როგორ მუშაობდა") if page.locator(".agent-log").count() else None
            page.unroute("**/api/demo/agent/runs")
            pocket = phone("customer/agent", "user")
            button = pocket.get_by_role("button", name=re.compile("^დავალებები"))
            expect(button).to_have_text("დავალებები · 1 გელოდებათ")
            expect(pocket.locator(".app > aside")).to_be_hidden()
            button.click()
            sheet = pocket.get_by_role("dialog", name="ჩემი დავალებები")
            expect(sheet.get_by_role("button", name="+ ახალი დავალება")).to_be_visible()
            for item in sheet.locator("button").all():  # every control of the sheet is on the screen
                where = item.bounding_box()
                assert where["x"] >= 0 and where["x"] + where["width"] <= 390, f"the task sheet is wider than the phone: {where}"
            overlay = sheet.bounding_box()
            assert (overlay["x"], overlay["y"]) == (0, 0) and overlay["width"] >= 390 and overlay["height"] >= 844, overlay
            assert pocket.evaluate("getComputedStyle(document.body).overflow") == "hidden"
            time.sleep(0.4)
            pocket.screenshot(path=out / "61-task-sheet-phone.png")  # what is on the screen: the overlay covers all of it
            print("  ok 61-task-sheet-phone")
            sheet.get_by_test_id("group-done").locator("button.task").first.click()
            expect(sheet).to_have_count(0)
            expect(pocket.locator(".task-head")).to_be_visible()
            # pausing releases whatever is waiting, so it comes last
            side.get_by_role("button", name="შეჩერება").click()
            expect(side.get_by_test_id("agent-line")).to_contain_text("აგენტი შეჩერებულია")
            expect(side.get_by_role("link", name="ჩართვა")).to_be_visible()
            reset_demo()
            with httpx.Client(base_url=base, timeout=60) as api:
                api.post("/api/mandates/compile", headers=auth, json={"user_text": "ლეპტოპი 3000 ლარამდე"}).raise_for_status()
            agent_screen(page)
            line = page.get_by_test_id("continue-draft")
            expect(line).to_contain_text("გაგრძელება: ლეპტოპი 3000 ლარამდე")
            expect(page.locator(".app > aside button.task")).to_have_count(0)  # a draft is not in the list
            shot(page, "62-draft-continue")
            line.get_by_role("button", name="მონახაზის წაშლა").click()
            expect(line).to_have_count(0)
            assert waiting
            task("დინამიკი 150 ლარამდე")  # leave something in the list for the phone steps that follow

        # a phone: no screen may scroll sideways, and the request box is there without scrolling
        def phone(route: str, *roles: str) -> Page:
            page = open_page(route, *roles, width=390)
            page.set_viewport_size({"width": 390, "height": 844})
            time.sleep(1.2)
            return page

        def fits(page: Page, name: str) -> None:
            overflow = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
            if overflow > 1:
                errors.append(f"{name} scrolls sideways at 390px by {overflow}px")
            shot(page, name)

        def console_words(page: Page) -> None:
            """The console speaks about the customer, and never prints a minus before a zero."""
            expect(page.locator("main")).not_to_contain_text("გკითხავთ")
            expect(page.locator("main")).not_to_contain_text("−0.00")
            expect(page.locator("main .devnet-chip")).to_have_count(0)  # nothing here is on devnet in mock mode

        def mandato_pages() -> None:
            """The tab is Mandato's console: its name, one lead per page, third-person wording."""
            reset_demo()
            task("ყურსასმენი 200 ლარამდე")
            for narrow in (False, True):
                page = phone("mandato/overview", "operator") if narrow else open_page("mandato/overview", "operator")
                if not narrow:
                    expect(page.get_by_role("navigation", name="როლები").get_by_role("link", name="Mandato", exact=True)).to_be_visible()
                for sub_page, lead in (("overview", "Mandato AI ყოველ გადახდას ამოწმებს"), ("policy", "ბანკი აწესებს წესებს, Mandato AI"),
                                       ("merchants", "Mandato AI თავად აფასებს მაღაზიებს"), ("audit", "ყოველი გადაწყვეტილება ხელმოწერილ ქვითარშია")):
                    page.goto(f"{base}/#/mandato/{sub_page}")
                    expect(page.locator("main p.lead").first).to_contain_text(lead)
                    expect(page.get_by_text("კონსოლი ბანკისთვის · TBC")).to_be_visible()
                    if sub_page == "policy":
                        more(page, "Advanced")
                        for title in ("Merchant score", "Customer score", "Payment rails"):
                            part(page, title)
                    time.sleep(0.8)
                    console_words(page)
                    (fits if narrow else shot)(page, f"70-mandato-{sub_page}{'-phone' if narrow else ''}")
                page.close()
            till = open_page("customer/bank-app", "user", "bank", width=520)
            expect(till.locator(".phone")).to_contain_text("აქ TBC ატარებს გადახდას")
            till.close()

        def no_repeated_chip(page: Page) -> None:
            """No verdict header says in a chip what its headline already says."""
            for head in page.get_by_test_id("verdict").all():
                sentence = head.locator("p").first.inner_text()
                for chip in head.locator(".chip").all_inner_texts():
                    assert chip not in sentence, f"the chip repeats the headline: {chip!r} under {sentence!r}"

        def nothing_says_devnet(page: Page) -> None:
            """In simulation no customer page claims to be on devnet."""
            for sub_page in ("agent", "orders", "wallet", "limits", "bank-app"):
                page.goto(f"{base}/#/customer/{sub_page}")
                page.reload()
                time.sleep(1.2)
                for closed in page.locator("main details.order > summary").all()[:3]:
                    closed.click()
                time.sleep(0.8)
                expect(page.locator("main")).not_to_contain_text(re.compile("devnet", re.I))
                no_repeated_chip(page)

        def five_scenarios() -> None:
            """The five Home buttons one after another, without a reset: the customer stays standard, and money that
            is only held is not called spent."""
            reset_demo()
            names = ("ჩვეულებრივი ყიდვა → გადაიხადა", "საეჭვო → გკითხავთ", "თავდასხმა მაღაზიის ტექსტში → დაბლოკა",
                     "ბარათზე უარი → სხვა ბარათი", "Solana: USDC გადახდა აგენტისთვის")
            page = open_page("customer/agent", "user")  # signed in; Home itself has no login
            with httpx.Client(base_url=base, timeout=60) as api:
                def quiet() -> None:
                    for _ in range(120):
                        if not any(r["status"] == "running" for r in api.get("/api/demo/agent/runs", headers=auth).json()):
                            return
                        time.sleep(0.5)

                for name in names:
                    page.goto(f"{base}/#/")
                    page.get_by_role("button", name=name).click()
                    expect(page.get_by_text("შეამოწმეთ, სანამ დაადასტურებთ")).to_be_visible()
                    page.get_by_role("button", name="ვადასტურებ და ვიწყებ ძებნას →").click()
                    sheet = page.get_by_role("dialog", name="bank confirmation")
                    sheet.get_by_test_id("pin").fill(settings.bank_pin)
                    sheet.get_by_role("button", name="ვადასტურებ").click()
                    expect(sheet).to_have_count(0)
                    time.sleep(1.5)
                    quiet()
                for _ in range(60):  # the parcel arrives a few seconds after the purchase
                    me = api.get("/api/user/profile", headers=auth).json()
                    if me["customer_score"]["score"] == 58:
                        break
                    time.sleep(1)
                score = me["customer_score"]
                assert (score["score"], score["tier"]) == (58, "standard"), score
                assert "AGENT_MANIPULATED" not in {r["code"] for r in score["reasons"]}, score
                spent, held = me["spent_this_month_gel"], me["held_this_month_gel"]
                assert spent > 0 and held > 0, me
                money = lambda v: f"{v:,.2f}".rstrip("0").rstrip(".") + " ₾"
                page.goto(f"{base}/#/customer/agent")
                footer = page.locator(".app > aside").get_by_test_id("agent-line")
                expect(footer).to_contain_text(f"დახარჯული {money(spent)} · დაკავებული {money(held)}")
                page.goto(f"{base}/#/customer/limits")
                expect(page.locator("main")).to_contain_text(f"დახარჯული: {money(spent)} · დაკავებული: {money(held)}")
                page.goto(f"{base}/#/customer/agent")
                waiting = [m for m in api.get("/api/mandates", headers=auth).json() if m.get("held_gel")]
                assert waiting, "something is waiting for an answer"
                task = max(waiting, key=lambda m: m["held_gel"])
                page.locator(".app > aside").get_by_test_id("group-waiting").locator("button.task").filter(
                    has_text=task["user_text"][:14]).click()  # the way a person opens it: from the list
                head = page.locator(".task-head")
                expect(head).to_contain_text(f"დაკავებული {money(task['held_gel'])} / {money(task['constraints']['budget_minor'] / 100)}")
                expect(head.get_by_test_id("task-pill")).to_have_text("გკითხავთ")
                shot(page, "71-five-scenarios-held")
            page.close()

        def ebook_usd() -> None:
            """The sentence from the bug report, to the end: a USDC shop, paid in USDC."""
            reset_demo()
            page = open_page("customer/agent", "user")
            empty_form(page)
            page.get_by_test_id("request").fill("E wigni minda 10 usd mde")
            page.get_by_role("button", name="მოძებნე").click()
            expect(page.get_by_test_id("rail-only")).to_contain_text("USDC")
            expect(page.locator("main")).not_to_contain_text(re.compile("devnet", re.I))
            expect(page.get_by_role("radio", name=re.compile("^ჯერ შემომთავაზე"))).to_have_attribute("aria-checked", "true")  # the standing choice
            page.get_by_role("button", name="ვადასტურებ და ვიწყებ ძებნას →").click()
            sheet = page.get_by_role("dialog", name="bank confirmation")
            expect(sheet.get_by_test_id("solana_wallet")).to_be_checked()
            expect(sheet).not_to_contain_text(re.compile("devnet", re.I))
            sheet.get_by_test_id("pin").fill(settings.bank_pin)
            sheet.get_by_role("button", name="ვადასტურებ").click()
            card = page.get_by_role("region", name="decision")
            expect(card.or_(page.locator(".card.bought")).first).to_be_visible()
            if card.count():
                expect(card).to_contain_text("USDC")
                if card.get_by_test_id("pin").count():
                    card.get_by_test_id("pin").fill(settings.bank_pin)
                card.get_by_role("button", name="კი, მიყიდე").click()
            bought = page.locator(".card.bought")
            expect(bought).to_contain_text("USDC")
            expect(bought).to_contain_text(re.compile("ციფრული თარო|აპ-გასაღები|კრიპტო დილსი"))
            expect(page.locator("main")).not_to_contain_text("მაინც მიყიდე")
            expect(page.locator(".app > aside").get_by_test_id("agent-line")).not_to_contain_text("დაკავებული")  # nothing is held now
            expect(bought.get_by_test_id("verdict")).to_contain_text("თქვენი დასტურით")
            expect(bought.get_by_test_id("verdict").locator(".chip")).to_have_count(0)
            no_repeated_chip(page)
            shot(page, "69-ebook-usd")
            nothing_says_devnet(page)
            page.goto(f"{base}/#/customer/agent")
            empty_form(page)
            page.get_by_test_id("request").fill("E wigni minda 0.5 usd mde")
            page.get_by_role("button", name="მოძებნე").click()
            page.get_by_role("button", name="ვადასტურებ და ვიწყებ ძებნას →").click()
            sheet.get_by_test_id("pin").fill(settings.bank_pin)
            sheet.get_by_role("button", name="ვადასტურებ").click()
            floor = page.get_by_test_id("dollar-floor")
            expect(floor).to_contain_text("0.5 $-მდე ვერ ვიპოვე. ყველაზე იაფი: 1.00 USDC")
            expect(page.locator(".task-head").get_by_test_id("task-pill")).to_have_text("გკითხავთ")
            waiting = page.locator(".app > aside").get_by_test_id("group-waiting")
            expect(waiting.locator("button.task")).to_contain_text("გკითხავთ")
            expect(page.locator(".app > aside").get_by_test_id("group-running")).to_have_count(0)
            expect(page.locator(".stage")).not_to_contain_text(re.compile("სხვა ვარიანტები|სხვა ვარიანტი არ მოიძებნა"))
            shot(page, "69b-ebook-too-low")
            floor.get_by_role("button", name="ბიუჯეტის გაზრდა").click()
            expect(page.locator(".card.review .quote")).to_contain_text("1 $")
            page.close()

        def bank_audit() -> None:
            """The bank's Audit page by customer, on a desktop and a phone."""
            reset_demo()
            task("ყურსასმენი 200 ლარამდე")
            task("ციფრული წიგნი 10 ლარამდე", cards=("solana_wallet",))  # the same request as the Solana button on Home
            desk = open_page("mandato/audit", "operator")
            people = desk.get_by_test_id("customers").get_by_role("button")
            expect(people).to_have_count(3)
            expect(people.nth(0)).to_have_attribute("aria-pressed", "true")  # the real customer is open first
            expect(people.nth(0)).to_contain_text("Customer score")
            expect(people.nth(0)).to_contain_text("USDC")
            rows = desk.get_by_test_id("audit-row")
            chain = desk.locator("[data-testid=audit-row][data-rail=solana_usdc]").first
            expect(chain).to_contain_text("USDC")
            expect(chain.locator(".proof")).to_contain_text("სიმულაცია")  # a simulated payment never gets an Explorer link
            expect(chain).not_to_contain_text("Devnet")
            for at in range(rows.count()):
                assert rows.nth(at).locator(".proof > *").count() <= 2, rows.nth(at).inner_text()
            expect(people.nth(1)).to_contain_text("დემო")
            expect(desk.locator("body")).not_to_contain_text(re.compile("საჩვენებელი|seeded"))
            expect(desk.get_by_test_id("console-verdict").first).to_contain_text(re.compile("^(გადაიხადა|ჰკითხა|დაბლოკა) · "))
            expect(desk.locator("[data-testid=audit-row][data-kind=checks] .what b")).to_have_text(re.compile(r"^ფასის შემოწმება ×\d+$"))
            expect(chain).to_contain_text("ქვითარი შემოწმდა")
            expect(desk.locator("[data-testid=audit-row][data-rail=tbc_card]").first).to_contain_text("ქვითარი შემოწმდა")
            shot(desk, "66-audit-customers")
            chips = desk.get_by_role("group", name="Payment rails")
            chips.get_by_role("button", name="Solana · USDC").click()
            expect(desk.locator("[data-testid=audit-row][data-rail=tbc_card]")).to_have_count(0)
            expect(chain).to_be_visible()
            chips.get_by_role("button", name="ყველა").click()
            desk.locator("[data-testid=audit-row][data-rail=tbc_card]").first.get_by_role("button", name="დეტალები").click()
            drawer = desk.get_by_role("dialog", name="intent receipt")
            expect(drawer).to_contain_text("ჯაჭვი მთელია")
            expect(drawer.get_by_role("button", name=re.compile("კი, მიყიდე|ვადასტურებ"))).to_have_count(0)
            expect(drawer.locator(".chain")).not_to_contain_text(re.compile("MANDATE_|PAYMENT_|DECISION"))
            expect(drawer).to_contain_text("(გადაწყვეტილების დროს)")
            console_words(desk)
            shot(desk, "67-audit-detail")
            drawer.get_by_role("button", name="დახურვა").click()
            log = desk.locator("section.card").filter(has=desk.get_by_role("heading", name="Audit log"))
            people.nth(1).click()
            expect(rows).to_have_count(4)
            expect(desk.get_by_test_id("transactions").locator("a")).to_have_count(0)
            expect(desk.locator("[data-testid=audit-row][data-rail=solana_usdc]")).to_have_count(0)
            log.get_by_role("checkbox", name="მხოლოდ ამ მომხმარებლის").check()
            expect(log).to_contain_text("ამ მომხმარებელზე ჩანაწერი არ არის")
            shot(desk, "68-audit-demo-customer")
            pocket = phone("mandato/audit", "operator")
            expect(pocket.get_by_test_id("audit-row").first).to_be_visible()
            for person in pocket.get_by_test_id("customers").get_by_role("button").all():
                assert person.bounding_box()["height"] < 52, "one line per customer on a phone"
            expect(pocket.get_by_test_id("selected-numbers")).to_contain_text("ამ თვეში")
            for line in pocket.get_by_test_id("selected-numbers").locator("> span").all():
                assert line.bounding_box()["height"] < 28, f"a number is broken over lines: {line.inner_text()}"
            first = pocket.get_by_test_id("audit-row").first
            rail, verdict = first.locator(".rail").bounding_box(), first.locator(".verdict").bounding_box()
            assert rail["y"] + rail["height"] <= verdict["y"] + 1 or rail["x"] + rail["width"] <= verdict["x"], "the rail and the verdict overlap"
            fits(pocket, "66-audit-phone")
            pocket.locator("[data-testid=audit-row][data-rail=solana_usdc]").first.get_by_role("button", name="დეტალები").click()
            expect(pocket.get_by_role("dialog", name="intent receipt")).to_be_visible()
            fits(pocket, "67-audit-detail-phone")
            for opened in (desk, pocket):
                opened.close()

        def advanced() -> None:
            """The bank's Advanced section, the Live feed and the customer's own score, on a desktop and a phone."""
            reset_demo()
            task("ყურსასმენი 200 ლარამდე")
            desk = open_page("mandato/policy", "operator")
            more(desk, "Advanced")
            titles = desk.locator("details.sub > summary > b").all_inner_texts()
            assert titles == ["როგორ ითვლება ქულა", "Merchant score", "Customer score", "Payment rails", "წონები",
                              "ზღვრები: რა ქულაზე რა ხდება", "ჩემი წესები"], titles
            assert desk.locator("details.sub[open]").count() == 0, "every sub-card of Advanced starts closed"
            formula = desk.locator("details.sub").first
            part(desk, "როგორ ითვლება ქულა")
            expect(formula.locator(".formula")).to_contain_text("Customer score")
            expect(formula.locator(".formula")).to_contain_text("Merchant score")
            for title in ("Merchant score", "Customer score", "Payment rails"):
                part(desk, title)
            rows = desk.get_by_test_id("rail-rows").locator("li")
            expect(rows).to_have_count(5)
            expect(desk.get_by_text("• შეცვლილი")).to_have_count(0)
            expect(desk.get_by_label("merchant_score.injection", exact=True)).to_be_hidden()  # penalties start folded
            expect(desk.get_by_label("merchant_score.trusted_from")).to_be_visible()
            expect(desk.get_by_label("customer_score.start")).to_be_visible()
            folded = desk.locator("details.penalties").first
            folded.locator("summary").click()
            expect(folded.locator("thead")).to_contain_text("მაქს.")
            expect(desk.get_by_label("merchant_score.injection", exact=True)).to_be_visible()
            desk.get_by_role("button", name="ახალი მომხმარებელი, უცნობი მაღაზია").click()
            expect(desk.get_by_test_id("trial")).to_contain_text("ASK")
            desk.get_by_label("merchant_score.trusted_from").fill("90")
            expect(desk.locator("details.sub").nth(1).locator("> summary")).to_contain_text("• შეცვლილი")
            desk.get_by_label("merchant_score.trusted_from").fill("80")
            desk.get_by_label("rail bank_account", exact=True).uncheck()
            dollars = desk.get_by_label("rail solana_usdc max_auto")
            dollars.press_sequentially("0.05")  # typed key by key: a ceiling in cents must survive being typed
            expect(dollars).to_have_value("0.05")
            dollars.fill("")
            desk.get_by_label("rail tbc_card max_auto").fill("900")
            shot(desk, "63-advanced-cards")
            desk.get_by_label("policy pin").fill(settings.operator_passcode)
            desk.get_by_role("button", name="შენახვა", exact=True).click()
            expect(desk.get_by_text("შენახულია", exact=True)).to_be_visible()
            pocket = phone("mandato/policy", "operator")
            more(pocket, "Advanced")
            for title in ("Merchant score", "Customer score", "Payment rails"):
                part(pocket, title)
            expect(pocket.get_by_test_id("rail-rows").locator("li")).to_have_count(5)
            fits(pocket, "63-advanced-phone")
            desk.goto(f"{base}/#/mandato/overview")
            chips = desk.get_by_role("group", name="Payment rails")
            expect(desk.get_by_role("heading", name="Live feed")).to_be_visible()
            expect(chips.get_by_role("button", name="TBC ბარათი")).to_be_visible()
            expect(chips.get_by_role("button", name="ანგარიში")).to_have_count(0)  # the bank switched it off
            shot(desk, "64-live-feed")
            fits(phone("mandato/overview", "operator"), "64-live-feed-phone")
            for seat, name in ((open_page("customer/limits", "user"), "65-limits-customer-score"),
                               (phone("customer/limits", "user"), "65-limits-customer-score-phone")):
                card = seat.get_by_test_id("customer-score")
                expect(card).to_contain_text(re.compile(r"Customer score \d+ / 100"))
                more(card, "რატომ?")
                expect(card).to_contain_text("საწყისი")
                more(seat, "დამატებითი პარამეტრები")
                expect(seat.get_by_role("switch", name="საბანკო ანგარიში (Open Banking)")).to_be_disabled()
                expect(seat.get_by_role("switch", name="TBC ბარათი")).to_be_enabled()
                for field in seat.locator(".setting label.money").all():
                    assert field.bounding_box()["height"] < 48, "the ₾ sign dropped under its number"
                expect(seat.locator("main")).not_to_contain_text("დაკავებული:")  # nothing is waiting here, so nothing is held
                (fits if seat.viewport_size["width"] < 1000 else shot)(seat, name)
            desk.goto(f"{base}/#/mandato/policy")
            desk.get_by_label("policy pin").fill(settings.operator_passcode)
            desk.get_by_role("button", name="საწყისზე დაბრუნება").click()
            expect(desk.get_by_text("საწყისი წესები დაბრუნდა")).to_be_visible()
            for opened in (desk, pocket):
                opened.close()

        five_scenarios()
        ebook_usd()
        mandato_pages()
        bank_audit()
        advanced()
        task_list(user)
        small = phone("customer/agent", "user")
        visible = [b for b in small.get_by_role("button", name="+ ახალი დავალება").all() if b.is_visible()]
        if len(visible) > 1:
            errors.append(f"B8: {len(visible)} new-task buttons on a phone")
        empty_form(small)
        time.sleep(0.5)
        box = small.get_by_test_id("request").bounding_box()
        if not box or box["y"] < 0 or box["y"] + box["height"] > 844:
            errors.append(f"the request box is below the fold on a phone: {box}")
        height = small.evaluate("document.querySelector('nav').getBoundingClientRect().height")
        if height > 70:
            errors.append(f"the phone header is {height}px tall")
        fits(small, "17-phone-home")
        expect(small.locator(".app > aside")).to_be_hidden()  # no list at the bottom of a phone page
        small.get_by_role("button", name=re.compile("^დავალებები")).click()
        small.get_by_role("dialog", name="ჩემი დავალებები").locator("button.task").first.click()
        expect(small.get_by_role("dialog", name="ჩემი დავალებები")).to_have_count(0)
        time.sleep(1.2)
        if small.evaluate("window.scrollY") > 5:
            errors.append("opening a task on a phone leaves it scrolled away")
        fits(small, "18-phone-task")
        listed = phone("customer/orders", "user")
        fits(listed, "19-phone-orders")
        for summary in listed.locator("details.order > summary").all()[:6]:
            boxes = [child.bounding_box() for child in summary.locator(":scope > *").all()]
            for at, one in enumerate(boxes):
                for other in boxes[at + 1:]:
                    apart = (one["x"] + one["width"] <= other["x"] + 1 or other["x"] + other["width"] <= one["x"] + 1
                             or one["y"] + one["height"] <= other["y"] + 1 or other["y"] + other["height"] <= one["y"] + 1)
                    assert apart, f"an order row overlaps itself on a phone: {one} {other}"
        fits(phone("customer/limits", "user"), "20-phone-limits")
        fits(phone("customer/bank-app", "user", "bank"), "21-phone-bank")
        small_home = phone("")
        fits(small_home, "21a-phone-home")
        branding(small_home, "phone")
        tabs_page = phone("customer/agent", "user")
        for route in ("customer/limits", "customer/agent", "customer/orders"):
            tabs_page.goto(f"{base}/#/{route}")
            expect(tabs_page.locator(".subnav a.on")).to_be_visible()
            time.sleep(0.3)
            box = tabs_page.locator(".subnav a.on").bounding_box()
            assert box["x"] >= -1 and box["x"] + box["width"] <= 391, f"B5: the active tab of {route} is off screen: {box}"
        tabs_page.close()
        pocket = phone("customer/wallet", "user")
        fits(pocket, "21c-phone-wallet-empty")
        for route, role in (("mandato/overview", "operator"), ("mandato/policy", "operator"), ("mandato/merchants", "operator"),
                            ("mandato/audit", "operator"), ("merchant", "merchant"), ("lab", "user")):
            fits(phone(route, role), f"21b-phone-{route.replace('/', '-')}")
        # a purchase in dollars and a declined card turned into an installment, on a desktop and on a phone
        def typed_task(page: Page, text: str, cards: tuple[str, ...] = ("card_visa",)) -> None:
            page.bring_to_front()
            agent_screen(page)
            empty_form(page)
            page.get_by_test_id("request").fill(text)
            page.get_by_role("button", name="მოძებნე").click()
            page.get_by_role("button", name="ვადასტურებ და ვიწყებ ძებნას →").click()
            sheet = page.get_by_role("dialog", name="bank confirmation")
            for card in ("card_visa", "card_mc_low"):
                sheet.get_by_test_id(card).set_checked(card in cards)
            sheet.get_by_test_id("pin").fill(settings.bank_pin)
            sheet.get_by_role("button", name="ვადასტურებ").click()
            expect(sheet).to_have_count(0)

        def abroad_and_on_credit(page: Page, bank_page: Page, tag: str, narrow: bool) -> None:
            def snap(target: Page, name: str) -> None:
                (fits if narrow else shot)(target, f"{name}-{tag}")

            reset_demo()
            typed_task(page, "დინამიკი 400 ლარამდე გლობალ ბოქსიდან")
            card = page.get_by_role("region", name="decision")
            expect(card.get_by_test_id("fx")).to_contain_text("TBC კომერციული კურსი")
            expect(card.get_by_test_id("fx")).to_contain_text("$")
            snap(page, "22-dollar-decision")
            if card.get_by_test_id("pin").count():
                card.get_by_test_id("pin").fill(settings.bank_pin)
            card.get_by_role("button", name="კი, მიყიდე").click()
            expect(page.locator(".card.bought").get_by_test_id("fx")).to_contain_text("≈")
            snap(page, "23-dollar-bought")

            # a declined card, installments off: another card is the only way offered, and it pays
            reset_demo()
            typed_task(page, "პორტატული დინამიკი 140 ლარამდე", ("card_mc_low",))
            refused = page.get_by_role("region", name="declined payment")
            expect(refused.locator(".option")).to_have_count(1)
            expect(refused.get_by_role("button", name="განვადებით ყიდვა")).to_have_count(0)
            pay = refused.get_by_role("button", name="ამ ბარათით გადახდა")
            expect(pay).to_be_disabled()
            refused.get_by_label("another card").select_option("card_visa")
            refused.get_by_test_id("pin").fill(settings.bank_pin)
            snap(page, "23a-declined-other-card")
            pay.click()
            expect(page.locator(".card.bought").get_by_test_id("verdict")).to_contain_text("გადაიხადა")
            snap(page, "23b-paid-with-other-card")
            reset_demo()

            page.goto(f"{base}/#/customer/limits")
            more(page, "დამატებითი პარამეტრები")
            page.get_by_role("switch", name="განვადება ნებადართულია").check()
            expect(page.get_by_text("PIN საჭიროა")).to_be_visible()  # credit is a loosening
            page.get_by_label("profile pin").fill(settings.bank_pin)
            page.get_by_role("button", name="შენახვა", exact=True).click()
            expect(page.get_by_text("შენახულია", exact=True)).to_be_visible()

            typed_task(page, "პორტატული დინამიკი 140 ლარამდე", ("card_mc_low",))
            offer = page.get_by_role("region", name="declined payment")
            expect(offer).to_contain_text("ბარათზე საკმარისი თანხა არ არის")
            options = offer.locator(".option")  # another card first, installments second
            expect(options).to_have_count(2)
            expect(options.nth(0)).to_contain_text("სხვა ბარათით გადახდა")
            expect(options.nth(1)).to_contain_text("განვადებით ყიდვა")
            snap(page, "24-declined-offer")
            offer.get_by_role("button", name="განვადებით ყიდვა").click()
            waiting = page.get_by_role("region", name="decision")
            expect(waiting).to_contain_text("განვადება ბანკში გელოდებათ")
            snap(page, "25-installment-waiting")
            bank_page.bring_to_front()
            application = bank_page.locator(".card.push").filter(has_text="ონლაინ განვადების განაცხადი")
            application.get_by_label("months").select_option("12")
            expect(application.get_by_test_id("estimate")).to_contain_text("სიმულაცია")
            expect(bank_page.locator("body")).not_to_contain_text("mock", ignore_case=True)
            expect(application.get_by_role("button", name="განვადების დადასტურება")).to_be_disabled()
            application.get_by_test_id("pin").fill(settings.bank_pin)
            snap(bank_page, "26-bank-installment")
            application.get_by_role("button", name="განვადების დადასტურება").click()
            expect(application).to_have_count(0)
            page.bring_to_front()
            expect(page.locator(".card.bought")).to_contain_text("განვადებით")
            snap(page, "27-installment-bought")

        abroad_and_on_credit(user, bank, "desktop", narrow=False)
        abroad_and_on_credit(phone("customer/agent", "user"), phone("customer/bank-app", "user", "bank"), "phone", narrow=True)
        reset_demo()
        pocket = phone("customer/agent", "user")
        pocket.goto(f"{base}/#/")
        pocket.get_by_role("button", name="Solana: USDC გადახდა აგენტისთვის").click()
        pocket.get_by_role("button", name="ვადასტურებ და ვიწყებ ძებნას →").click()
        sheet = pocket.get_by_role("dialog", name="bank confirmation")
        sheet.get_by_test_id("pin").fill(settings.bank_pin)
        sheet.get_by_role("button", name="ვადასტურებ").click()
        card = pocket.get_by_role("region", name="decision")
        card.get_by_role("button", name="კი, მიყიდე").click()
        bought = pocket.locator(".card.bought")
        title = bought.locator(".product-head h3")
        lines = title.evaluate("h => h.clientHeight / parseFloat(getComputedStyle(h).lineHeight)")
        assert lines <= 2.2, f"B5: the product title takes {lines:.1f} lines"
        head, revoke = pocket.locator(".task-head h1").bounding_box(), pocket.locator(".task-head > button").bounding_box()
        assert revoke["y"] < head["y"] + head["height"] and revoke["x"] > head["x"] + head["width"] - 2 and revoke["x"] + revoke["width"] <= 391, \
            f"B5: the revoke button is not on the title row: {head} {revoke}"
        more(bought, "რატომ?")
        expect(bought.get_by_test_id("receipt-badge")).to_contain_text("დადასტურებული")
        fits(pocket, "53-phone-usdc-card")
        pocket.goto(f"{base}/#/customer/orders")
        for summary in pocket.locator("details.order > summary").all()[:4]:
            title, price = summary.locator(":scope > *").nth(1).bounding_box(), summary.locator(":scope > *").nth(2).bounding_box()
            state = summary.locator(":scope > *").nth(0).bounding_box()
            assert state["y"] + state["height"] <= title["y"] + 1 and title["x"] + title["width"] <= price["x"] + 1, \
                f"a USDC order row overlaps on a phone: {state} {title} {price}"
        fits(pocket, "53b-phone-usdc-orders")
        pocket.goto(f"{base}/#/customer/agent")
        crypto_screens(pocket, phone("mandato/overview", "operator"), phone(""), "phone")
        store_screens(pocket, phone("merchant", "merchant"), phone("mandato/merchants", "operator"), "phone")
        for narrow in (pocket,):
            over = narrow.evaluate("document.documentElement.scrollWidth - window.innerWidth")
            if over > 0:
                errors.append(f"a crypto screen scrolls sideways at 390px by {over}px")
        browser.close()

    # leave the demo ready for the next person: not paused, clean history
    with httpx.Client(base_url=base, timeout=30) as api:
        api.post("/api/demo/reset", json={"with_history": True}, headers=auth).raise_for_status()

    if errors:
        print("\nBrowser errors:\n  " + "\n  ".join(errors))
        raise SystemExit(1)
    print(f"\nUI check passed. Screenshots: {out}")


if __name__ == "__main__":
    main()
