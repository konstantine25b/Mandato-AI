# TBC API mocks: Exchange Rates and Online Installment

**MOCK ONLY.** The mock bank (`payments/`, port 8002) answers these paths itself. By default nothing leaves the machine; the rates and loan terms are invented. Pages read on 2 December 2026.

Contract tests: `tests/test_tbc_contracts.py` (JSON schemas that forbid extra fields).

## Switching to TBC's test environment

```bash
TBC_BASE_URL=https://test-api.tbcbank.ge      # the switch; empty = the mock
TBC_API_KEY=...  TBC_API_SECRET=...           # your developer app
TBC_INSTALLMENT_MERCHANT_KEY=...  TBC_CAMPAIGN_ID=...
```

No code changes are needed. Three things behave differently there, and **none has been tried against TBC**: the customer approves on TBC's own page (the `redirect` URL) instead of the mock bank screen, Mandato AI then polls the status every few seconds and confirms on status 5, and the mock-only `/_sim/...` controls do not exist.

This switch covers Exchange Rates and Online Installment only. The older tpay and Open Banking mocks use their own settings and have known deviations (see README, "Real vs mock").

## Exchange Rates

Base `/v1/exchange-rates`. Header `apikey` on every call. Client: `payments/tbc_rates.py`.

| Endpoint | Request | Response 200 | Docs |
|---|---|---|---|
| `GET /commercial` | `currency` optional, comma separated, any case | `{base:"GEL", commercialRatesList:[{currency, buy, sell}]}` | [commercial](https://developers.tbcbank.ge/docs/exchangerates-get-commercial-rates) |
| `GET /commercial/convert` | `amount, from, to` (all required) | `{from, to, amount, value}` | [convert](https://developers.tbcbank.ge/docs/exchangerates-convert-with-commercial-rates) |
| `GET /nbg` | `currency`, `date=YYYY-MM-DD` optional | `[{currency, value}]` | [official](https://developers.tbcbank.ge/docs/exchangerates-get-official-rates) |
| `GET /nbg/convert` | `amount, from, to` | `{from, to, amount, value}` | [official convert](https://developers.tbcbank.ge/docs/exchangerates-convert-with-official-rates) |

Errors are problem JSON `{type, title, status, detail, systemCode, code}`, copied from the [API reference](https://developers.tbcbank.ge/reference/exchangerates-get-commercial-rates-api); `type` is `https://developers.tbcbank.ge/error-reference#type-<status>`, `systemCode` is `System code for problem is exchange-rates.<status>.001`, `code` is empty.

| Case | Status | title |
|---|---|---|
| missing or wrong `apikey` | 401 | `Invalid Api Key` (detail `Please make sure api key is valid`) |
| `amount` missing or not above zero | 400 | `'Amount' must not be empty.'Amount' must be greater than '0'.` |
| non-numeric amount, missing `from`/`to`, bad `date` | 400 | `Invalid input parameter.` |
| unknown currency | **500** | `` Invalid currency code: `AAA` `` |
| unknown path | 404 | `Not Found` |

## Online Installment

Client: `payments/tbc_installments.py`. [Overview](https://developers.tbcbank.ge/docs/installment-overview).

**Token** ([docs](https://developers.tbcbank.ge/docs/installment-get-access-token)): `POST /oauth/token`, Basic auth `apikey:secret`, form `grant_type=client_credentials&scope=online_installments` → `{access_token, token_type:"BearerToken", scope, issued_at (string), expires_in}`. Every call below sends `Authorization: Bearer …`; the docs ask for no `apikey` header there.

| Endpoint | Request body | Success | Docs |
|---|---|---|---|
| `POST /v1/online-installments/applications` | `merchantKey*, campaignId, invoiceId, priceTotal*, products*[{name, price*, quantity*}]` | 201 `{sessionId}` + `Location` header | [initiate](https://developers.tbcbank.ge/docs/installment-initiate-online-installment-application) |
| `POST …/applications/{sessionId}/confirm` | `{merchantKey}` | 200 `{"id": null}` | [confirm](https://developers.tbcbank.ge/docs/installment-confirm-application) |
| `POST …/applications/{sessionId}/cancel` | `{merchantKey}` | 200 `{"id": null}` | [cancel](https://developers.tbcbank.ge/docs/installment-cancel-application) |
| `GET …/applications/{sessionId}/status` | `{merchantKey}` (a GET with a body) | `{amount, contributionAmount, statusId, description}` | [status](https://developers.tbcbank.ge/docs/installment-get-application-status) |
| `GET …/merchant/applications/status-changes` | `{merchantKey, take}` | `{synchronizationRequestId, totalCount, statusChanges[{sessionId, statusId, statusDescription, changeDate, amount, contributionAmount}]}` | [changes](https://developers.tbcbank.ge/docs/installment-merchant-application-statuses) |
| `POST …/merchant/applications/status-changes-sync` | `{merchantKey, synchronizationRequestId}` | 200, empty | [sync](https://developers.tbcbank.ge/docs/installment-merchant-application-status-sync) |

Test credentials accepted: `MerchantIntegrationTesting` / campaign `1` (request samples) and `000000000-ce21da5e-da92-48f3-8009-4d438cbcc137` / `204` ([credentials page](https://developers.tbcbank.ge/docs/installment-getting-merchant-credentials)).

### Errors (two documented shapes)

Shape A, `{code, userMessage, systemMessage, info}`, from the screenshots on the [testing page](https://developers.tbcbank.ge/docs/installment-testing-with-postman); `code` is `Online-Installment-Merchant-API.<status>.undefined`:

| Status | message |
|---|---|
| 400 | `FullPriceInCoins is missing` · `FullPriceInCoins is invalid. Value must be greater then zero` (sic) · `Product(s) was not specified` · `Product price is missing` · `Product quantity is missing` · `Product quantity is invalid. Value must be 1 or more` · `Product price and full prices does not match` |
| 404 | `Merchant was not found` · `Merchant is deactivated` |
| 401 | `Cannot confirm installment. Expired confirmation date` |
| 400 (status without merchantKey) | code `online-installments.400.001`, userMessage empty, systemMessage `ველის შევსება სავალდებულოა` |

Shape B, problem JSON, from the guide pages and reference:

| Status | title | systemCode ends | type |
|---|---|---|---|
| 401 | `Active installment with sessionId not exists` | `Online-Installment-Merchant-API.401.001`, code `001` | `…/docs/error-type-401` |
| 400 | `Invalid SynchronizationRequestId parameter value` | `…400.001`, code `001` | `…/docs/error-type-400` |
| 404 (status-changes) | `Merchant was not found` | `…404.001`, code `001` | `…/error-reference#type-404` |
| 401 (token) | `Invalid access-token` / `Invalid Api Key` | `online-installments.401.001` | `…/error-reference#type-401` |

### Statuses and lifecycle

Status ids 0–13 as listed on the status page. In the mock: created `0` → the customer approves `5` or declines `6` on the bank screen → merchant confirm `8`; merchant cancel `7`; expiry `3` (24 h pending, 30 days once approved).

## Where the docs disagree, and what was chosen

| Point | Conflict | Chosen |
|---|---|---|
| Rates list key | parameter table says `commercialRates`, sample and schema say `commercialRatesList` | the sample |
| Unknown currency | one might expect 400 | 500, as the reference shows |
| Price mismatch | one might expect problem JSON | shape A, the only documented body |
| `type` URL | guide pages `docs/error-type-N`, reference `error-reference#type-N` | the guide where the guide shows the body, else the reference |
| Unknown session | testing screenshot shows shape A, confirm/cancel pages show problem JSON | problem JSON |
| `expires_in` | text says milliseconds, sample is 7775999 | seconds (90 days) |

## Assumptions (marked `# ASSUMPTION` in code)

- Every currency is quoted per 1 unit; rates are invented, fixed per day, buy < NBG < sell.
- A date with no published rate (the future) is `Invalid input parameter.`
- `priceTotal` is compared with the sum of `price × quantity`.
- Confirm works only on status 5; anything else is "not exists". A disbursed application (8) can still be cancelled, which is how a return works here. TBC documents no partial cancellation.
- Wrong `grant_type`/`scope`: the reference's sample is copied from another API, so the generic title is used.
- Default `take` is 100. `MerchantDeactivated` stands for a deactivated merchant.

## How the product uses them

- **Foreign prices** (გლობალ ბოქსი signs in USD): Mandato AI converts the signed checkout at the TBC **commercial sell** rate before hard limits, budget and price comparison. The rate of the decision is the rate charged. The receipt stores amount, currency, rate, rate type and time. Without a rate nothing foreign is bought (`FX_UNAVAILABLE`).
- **Installments** are credit: never automatic, offered only when the standing rule "განვადება ნებადართულია" is on (default off, PIN to enable) and under its maximum, either from the decision card or after a card decline for insufficient funds. Approval is on the bank screen with the PIN (declining there is the customer declining, status 6; cancelling on the shopping screen is the merchant cancelling, status 7); the monthly figure there is a mock estimate. Mandato AI places the order, then confirms the application. The closed payment mandate's `risk_data` carries `instrument: "tbc_online_installment"`, `sessionId` and `months`. Reject, pause, revoke, expiry and return cancel the application.
- In reality the **merchant** confirms an installment. Here Mandato AI does it on the merchant's behalf.
