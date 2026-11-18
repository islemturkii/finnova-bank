# FinNova Bank REST API (Week 5)

> Since the wallet project this app also has the **Wallet** context (wallets, card top-up with Stripe test mode or the mock gateway). See [`../Wallet/README.md`](../Wallet/README.md). This README describes the Week 5 part. The Week 5 version as submitted is in the git tag `week5-submission`.

This folder has our REST API for the FinNova Bank app:

| File | What it is |
| --- | --- |
| `openapi.yaml` | OpenAPI 3.0 specification of the five endpoints (deliverable 1) |
| `swagger.html` | Swagger UI page to read and test the API (deliverable 2) |
| `app.py` | Flask server with the five endpoints |
| `domain.py` | Business rules and value objects from our DDD domain model |
| `database.py` | SQLite tables and demo data |
| `test_api.py` | Automated tests (pytest) |
| `screenshots/` | Swagger UI test runs of all five endpoints |

## How to run it

You need Python 3.10 or newer.

```bash
pip install -r requirements.txt
python app.py
```

Then open **http://localhost:8000/docs** in the browser.

1. Click **Authorize** and enter `finnova-demo-token`.
2. Open an endpoint, change the example if you want, and click **Execute**.

The database file `finnova.db` is created on the first start. Delete it to reset the demo balances.

To run the tests:

```bash
pytest -v
```

## Demo data

There is no deposit endpoint in this task, so a new account always starts with 0.00. To be able to test payments we added one demo customer with two EUR accounts:

| Account | IBAN | Balance | Daily limit |
| --- | --- | --- | --- |
| `ACC-DEMO0001` | HU94 9990 0010 0000 0000 0000 0001 | 5000.00 EUR | 2000.00 EUR |
| `ACC-DEMO0002` | HU67 9990 0010 0000 0000 0000 0002 | 50.00 EUR | 2000.00 EUR |

## Suggested demo order in Swagger

| # | Endpoint | What to do | Result |
| --- | --- | --- | --- |
| 1 | `POST /customers` | Use the example (change the e-mail if you run it twice) | `201`, status `VERIFIED` |
| 2 | `POST /accounts` | Put the new `customerId` in the body | `201`, balance `0.00`, new IBAN |
| 3 | `GET /accounts/{accountId}` | `ACC-DEMO0001` | `200`, balance `5000.00` |
| 4 | `POST /payments` | Example "To another FinNova account" | `201`, status `SETTLED` with a receipt |
| 5 | `POST /payments` | Example "Not enough money", new Idempotency-Key | `201`, status `REJECTED`, reason `INSUFFICIENT_FUNDS` |
| 6 | `GET /transactions` | `accountId=ACC-DEMO0001` | `200`, the DEBIT of step 4 is on top |

Screenshots of each step are in `screenshots/`.

## How the API follows our earlier models

We built the API from our DDD domain model, so the JSON uses the same names as the class diagram.

| Endpoint | Bounded context | Aggregate | BPMN stage |
| --- | --- | --- | --- |
| `POST /customers` | Customer Onboarding | `Customer` with `PersonalDetails`, `ContactInfo`, `Address`, `IdentityDocument` | 1. Registration |
| `POST /accounts` | Accounts | `Account` with `IBAN`, `Money` | 3. Account opening |
| `GET /accounts/{id}` | Accounts | `Account` | 4/5. Dashboard |
| `POST /payments` | Payments | `Payment` with `Beneficiary`, `RiskCheckResult`, `Receipt` | 5. Fund transfer |
| `GET /transactions` | Accounts | `LedgerEntry` | 5. Statement |

Rules (invariants) from the domain model that the server checks:

- **Customer:** must be 18 or older, document not expired, e-mail unique. Only a `VERIFIED` customer can open an account. After the first account the status becomes `ACTIVE`.
- **Account:** the balance can never go below zero. Every debit or credit creates a `LedgerEntry`.
- **Payment:** money only moves after the risk check approved it. The status goes `SUBMITTED -> APPROVED -> SETTLED`, or `SUBMITTED -> REJECTED`.

### Two BPMN gateways, two kinds of error

In the BPMN fund transfer there are two different checks, and we kept them apart in the API:

- **"Details valid?"** If the request is wrong (bad IBAN, wrong format, currency does not match the account), the payment goes back to the customer for correction. The API answers `400` or `422` and no payment is created.
- **"Funds and limits OK?"** If the details are fine but the risk check fails (not enough money, daily limit, fraud rule), the payment is not executed. The API still answers `201`, because the bank has to keep the rejected payment for audit. `status` is `REJECTED` and `rejectionReason` says why.

### Things we simplified on purpose

- **KYC:** the KYC and Compliance context is not part of this task. The server approves every new customer at once (`AUTO_APPROVE_KYC` in `app.py`). If you set it to `False`, new customers stay `REGISTERED` and `POST /accounts` returns `409 CUSTOMER_NOT_VERIFIED`.
- **Authentication:** one fixed bearer token instead of real login and sessions.
- **Payment network:** a payment to another bank is settled at once with a fake `NPN-...` reference. In the real system this is an ISO 20022 message and the answer comes later.
- **Fraud rule:** only one rule. More than 5 payments from the same account in 10 minutes gives a fraud score of 80, and 70 or more is rejected.

## API design choices

- **Money as a string** (`"25.00"`) together with the currency, so there are no float rounding errors. In the database we store cents as integers.
- **Idempotency-Key header** on `POST /payments`, so a retry from the app cannot pay twice. Same key and same body returns the first payment with `200`. Same key with a different body returns `409`.
- **One error format** for every error: `status`, `error` (a code for programs), `message` (for people) and `timestamp`.
- **Pagination** on `GET /transactions` with `page` and `size`, newest entries first.
- **Location header** on `POST /accounts`, pointing to the new account.
- Personal data is kept small in responses: the document number is masked (`****56AB`).

## What changed compared to the first version

The first version worked, but it did not match our UML and DDD deliverables. We changed:

- Request and response bodies now use the domain model classes (`PersonalDetails`, `Money`, `Beneficiary`, `RiskCheckResult`, `Receipt`, `LedgerEntry`) instead of flat fields.
- Payments go to a **beneficiary IBAN**, like in the BPMN, instead of only between two internal account IDs. Internal IBANs are credited, other IBANs go to the (simulated) payment network.
- Added the payment statuses, the daily limit, the fraud rule and the customer statuses from the domain model.
- Moved from a hand-written `http.server` to Flask, and split the code into routes, domain rules and database.
- The tests use the Flask test client and cover all five endpoints and the main error cases.
