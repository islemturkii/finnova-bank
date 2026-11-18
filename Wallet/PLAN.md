# FinNova Wallet: project plan (3 weeks)

Fintech course, ELTE, 2026/27 autumn semester
Group project, FinNova Bank

## 1. What we have to build

The task is a digital wallet and payment app for FinNova Bank. It needs four features:

| Feature | What it means for us |
| --- | --- |
| Digital Wallet | A customer has a wallet with a balance. They can see it and add money to it. |
| P2P Transfer | A customer sends money from their wallet to another customer's wallet. |
| QR Payment | One side creates a payment as a QR code, the other side scans it and pays. |
| Payment History | A customer sees a list of their old wallet transactions. |

The deliverables are:

1. A working digital wallet with balance management.
2. A payment workflow that shows transfers, QR payments and a payment gateway integration.
3. Screenshots of the main features.

## 2. What we reuse from the earlier weeks

We do not start from zero. In the earlier weeks we made the BPMN customer journey, the UML and DDD models, and in Week 5 the REST API (folder `API/`). The API already has:

- Customers, accounts and payments in SQLite, with money stored in cents.
- The `Money` and `IBAN` value objects in `domain.py`.
- A risk check (enough balance, daily limit, simple fraud rule) with the statuses `SUBMITTED -> APPROVED -> SETTLED` or `REJECTED`.
- `Idempotency-Key` on payments, so a retry cannot pay twice.
- Ledger entries for every debit and credit, and `GET /transactions` with pagination.
- One error format, bearer token, Swagger UI, pytest tests.

Our idea is to add the wallet as a new bounded context, **Wallet**, next to Customer Onboarding, Accounts and Payments. We build it **inside the existing Flask app in `API/`**: same database, same `openapi.yaml`, same pytest setup. So the wallet uses the real customers from Week 5 and the code we already have (database helpers, `Money`, the risk check, the error format, the token). The Week 5 submission is kept in git with the tag `week5-submission`, and the Week 5 tests must keep passing. The React frontend goes into `Wallet/frontend/`.

## 3. How we want to build it

### Tech

| Part | What we use |
| --- | --- |
| Backend | The existing Flask app in `API/` (Python 3.10+), with new wallet endpoints |
| Database | SQLite (`finnova.db`), adding the `wallets` and `wallet_transactions` tables (and the other wallet tables below) |
| Frontend | React project in `Wallet/frontend/`, made with Vite, React Router for the pages. Needs Node.js 20+. In development it runs with `npm run dev`, for the demo Flask serves the build at `/app/` |
| QR code generation | The Python `qrcode` library |
| QR scanning | The `html5-qrcode` JavaScript library, plus an "upload QR image" option (and pasting the code text as a last backup) |
| Payment gateway | Stripe in test mode, used for topping up the wallet by card |
| Gateway fallback | A small mock gateway class with the same interface as Stripe |
| API docs and testing | Add the new endpoints to `openapi.yaml`, keep Swagger, keep pytest |

Git: one repo, a branch for each feature, merge to `main` after someone else checked it.

### Payment gateway

We cannot use real money, so the wallet top-up uses **Stripe in test mode** with Stripe Checkout. Test mode only works with test keys (`sk_test_...`) and test cards, no real card is ever charged.

1. The app calls `POST /wallets/{walletId}/topups`. Our server creates a Stripe Checkout Session with the amount, and puts our top-up ID and wallet ID in the metadata.
2. The user is sent to the Stripe checkout page and types a test card number. A declined card can be tried again with another card.
3. Stripe calls our webhook (`POST /gateway/webhook`). The call is signed (`Stripe-Signature`, HMAC-SHA256) and we check it with the Stripe library. On our laptops the Stripe CLI forwards the webhooks: `stripe listen --forward-to localhost:8000/gateway/webhook`.
4. Only when the webhook says the payment succeeded do we credit the wallet. Then Stripe sends the user back to our dashboard.

**Mock gateway (fallback).** Stripe needs an account, keys, the Stripe CLI and internet. So `gateway.py` also has a `MockGateway` class with the **same interface** as `StripeGateway` (`create_checkout()` and `parse_webhook()`). It has its own fake checkout page and sends signed webhooks in the same way. The server uses Stripe when `STRIPE_SECRET_KEY` is set and the mock otherwise, so the rest of the app does not know which one it talks to. The tests always use the mock, and test the Stripe part with fake signed Stripe events, so `pytest` runs without internet.

Test cards (the same for both gateways):

| Card number | Result |
| --- | --- |
| 4242 4242 4242 4242 | Payment succeeds |
| 4000 0000 0000 0002 | Card declined |
| 4000 0000 0000 9995 | Insufficient funds on the card |

### Data model (first idea, can change)

| Table | Main fields |
| --- | --- |
| `wallets` | wallet_id, customer_id, currency, balance_cents (never below 0), daily_limit_cents, status (ACTIVE / FROZEN), created_at |
| `wallet_transactions` | tx_id, wallet_id, type, direction (DEBIT / CREDIT), amount_cents, counterparty, reference, status, created_at |
| `transfers` | transfer_id, idempotency_key, from_wallet, to_wallet, amount_cents, status, rejection_reason, created_at |
| `qr_requests` | qr_id, receiver_wallet, amount_cents, reference, status (PENDING / PAID / EXPIRED / CANCELLED), expires_at, paid_by, signature |
| `gateway_payments` | payment_id, wallet_id, gateway (stripe / mock), gateway_ref (Stripe session ID), amount_cents, status (CREATED / SUCCEEDED / FAILED), card_last4, failure_reason, created_at |
| `gateway_events` | event_id, payment_id, received_at (so the same webhook event is only booked once) |

Transaction types: `TOPUP`, `P2P_OUT`, `P2P_IN`, `QR_PAY`, `QR_RECEIVE`.

### Endpoints (first idea)

| Method and path | What it does | Feature |
| --- | --- | --- |
| `POST /api/v1/wallets` | Create a wallet for a customer | Wallet |
| `GET /api/v1/wallets/{walletId}` | Get the wallet and the balance | Wallet |
| `POST /api/v1/wallets/{walletId}/topups` | Start a top-up, returns the checkout URL (Stripe or mock) | Wallet, Gateway |
| `GET /api/v1/wallets/{walletId}/topups/{topupId}` | Status of a top-up (for the page after the checkout) | Wallet, Gateway |
| `POST /gateway/webhook` | Stripe or the mock gateway tells us if the card payment worked | Gateway |
| `/mock-gateway/...` | Checkout page, pay and cancel of the mock gateway (only used without Stripe) | Gateway |
| `POST /api/v1/transfers` | Send money to another wallet (by wallet ID, phone or e-mail) | P2P |
| `POST /api/v1/qr-payments` | Create a QR payment request, returns the QR code | QR |
| `GET /api/v1/qr-payments/{qrId}` | Check the status of a QR request | QR |
| `POST /api/v1/qr-payments/{qrId}/pay` | Pay a scanned QR code | QR |
| `GET /api/v1/wallets/{walletId}/transactions` | Payment history, with filter by type and date, and pages | History |

### Rules we want to keep

- The balance can never go below zero. A transfer and its two ledger lines happen in one database transaction, so money is never lost or created.
- P2P and QR payments go through the same risk check as in Week 5 (balance, daily limit, fraud rule). A rejected payment is still saved with the reason.
- You cannot send money to your own wallet.
- A QR code is valid for 10 minutes and can only be paid once. The QR content has a signature, so if someone changes the amount in the code the server refuses it.
- `Idempotency-Key` on transfers and QR payments, like in Week 5.
- The wallet is only credited after the gateway webhook says `succeeded`, never just because the browser said so.

### Screens for the demo

1. Pick a demo user (we skip real login, same as the fixed token in Week 5).
2. Wallet dashboard: balance, buttons for Top up, Send, Receive with QR, Pay with QR, History.
3. Top up: amount, then the Stripe Checkout page (or the mock checkout page) with the card form, then back to the dashboard.
4. Send money: receiver, amount, note, confirm screen, result.
5. Receive with QR: amount and note, then the QR code shows up and the page waits until it is paid.
6. Pay with QR: scan or upload the QR, see who gets the money, confirm.
7. History: list with type, amount, other person, date and status, plus filters.

For the demo we open two browser windows side by side, one as Alex and one as a second demo user, so you can see the money leave one wallet and arrive in the other.

## 4. Who does what

We split the work by feature so we do not edit the same files all the time. Everyone writes the tests for their own part.

| Member | Main part | Also helps with |
| --- | --- | --- |
| Member 1 | Wallet backend: tables, create wallet, balance, history endpoint | Database and code review |
| Member 2 | P2P transfers and QR payments (backend) | Risk check, idempotency |
| Member 3 | Stripe test mode, mock gateway, webhook, top-up flow | Security parts (webhook signature, QR signature) |
| Member 4 | React frontend and the QR scanner | Helps the others with React, screenshots, README, final demo |

(Names to be filled in at the first meeting. If we are only three, Member 4's work is split between the others and Member 3 takes the screenshots.)

## 5. Timeline

We meet twice a week: a short call on Monday to split the tasks, and on Thursday to show what works. 23 October is a national holiday, so in week 1 the Thursday meeting moves to Wednesday 22 October.

### Week 1 (19 to 25 October): set up and the wallet itself

Goal: by Sunday a customer has a wallet, can see the balance and can top it up through the fake gateway, in the API (Swagger) at least.

| Task | Who | Done when |
| --- | --- | --- |
| Set up the repo, branches, `.gitignore`, `requirements.txt`, the React project (`package.json`) | Member 1 | Everyone can clone and run the app |
| Install Node.js 20+ and go through the React "Quick Start" on react.dev | All | Everyone can run `npm run dev` |
| Read the task together, agree on this plan, write the names in section 4 | All | Plan merged to `main` |
| Draw a small BPMN or sequence diagram for top-up, P2P and QR payment | Member 4 | Diagrams in `Wallet/docs/` |
| Add the Wallet context to the existing Flask app in `API/`, tag the Week 5 state in git | Member 1 | App starts, old tests still pass |
| Tables `wallets` and `wallet_transactions`, demo wallets for two users | Member 1 | Two demo wallets with money after the first start |
| `POST /wallets` and `GET /wallets/{id}` | Member 1 | Works in Swagger, tests pass |
| First version of `gateway.py`: Stripe Checkout in test mode, and the mock gateway with the same interface | Member 3 | A top-up can be paid with the 4242 card, with the mock and with Stripe |
| Stripe account (test mode only) and the Stripe CLI for the webhooks | Member 3 | A top-up with Stripe works on at least one laptop |
| Webhook with signature check (Stripe and mock), top-up credits the wallet | Member 3 | Wallet balance goes up after a successful card payment, nothing happens for a declined card |
| Set up the React project (Vite), first layout and the dashboard page | Member 4 | Dashboard shows the real balance from the API |
| Read about QR payment standards (EPC QR for SEPA, EMVCo merchant QR) to decide our QR content format | Member 2 | Short note in `Wallet/docs/qr-format.md` |

### Week 2 (26 October to 1 November): P2P transfers, QR payments, history

Goal: by Sunday all four features work end to end in the browser, even if they do not look nice yet.

| Task | Who | Done when |
| --- | --- | --- |
| `POST /transfers` with risk check, idempotency and one DB transaction | Member 2 | Money moves between the two demo wallets, rejected cases saved with a reason |
| Find receiver by wallet ID, phone or e-mail | Member 2 | All three ways work, unknown receiver gives a clear error |
| `POST /qr-payments`: create request, signed payload, QR PNG with the `qrcode` library | Member 2 | QR code can be opened in the browser and scanned with a phone app |
| `POST /qr-payments/{id}/pay` with expiry and "only once" check | Member 2 | Second payment of the same QR and an expired QR are refused |
| `GET /wallets/{id}/transactions` with type filter, date filter and pages | Member 1 | History shows top-ups, P2P and QR lines in the right order |
| Send money page and confirm screen (React) | Member 4 | Transfer can be done from the browser |
| Receive with QR page (React, shows QR, checks the status every few seconds) | Member 4 | Page changes to "Paid" when the other user pays |
| Pay with QR page (React) with `html5-qrcode`, plus upload and paste as backup | Member 4 | Works with the laptop camera or an uploaded image |
| Top-up page (React): amount, go to Stripe Checkout or the mock checkout, come back to the dashboard | Member 3 with Member 4 | Full top-up flow works from the browser, with Stripe and with the mock |
| Tests for transfers, QR and gateway, including the error cases | Members 2 and 3 | `pytest` is green |
| Thursday: first full run-through of the demo together | All | List of bugs written down as GitHub issues or in our chat |

### Week 3 (2 to 8 November): fixing, screenshots, submission

Goal: a clean demo, screenshots of every feature and a README that explains everything.

| Task | Who | Done when |
| --- | --- | --- |
| Fix the bugs from the week 2 run-through | All | Bug list empty or moved to "known limitations" |
| History page with filters, better look for all pages | Member 4 | All pages use the same style and work on a small screen |
| OpenAPI file and Swagger page for the new endpoints | Member 1 | Every endpoint is in `openapi.yaml` with examples |
| Test the Stripe top-up on two laptops, write the Stripe setup steps in the README | Member 3 | Someone who did not build it can set up Stripe from the README |
| Reset script for the demo data, so the screenshots always start the same | Member 1 | `python reset_demo.py` gives fresh balances |
| Take the screenshots (list in section 6) | Member 4 with Member 3 | All screenshots in `Wallet/screenshots/` with numbered names |
| README: how to run, demo steps, design choices, what we simplified | Member 1 with all | Someone who did not work on it can run the demo from the README |
| Final check: fresh clone, `pip install`, `npm install`, run tests, run the demo | Member 2 | Works on at least two laptops (Mac and Windows) |
| Submit | All | Before the deadline, with one day spare |

## 6. Screenshots we need

| # | Screenshot | Shows |
| --- | --- | --- |
| 01 | Dashboard with the balance | Wallet |
| 02 | Create wallet in Swagger (201) | Wallet |
| 03 | Top-up form and Stripe Checkout (or mock checkout) with test card | Gateway |
| 04 | Top-up succeeded, new balance | Wallet, Gateway |
| 05 | Top-up with declined card, balance not changed | Gateway |
| 06 | Send money, confirm screen | P2P |
| 07 | Transfer done, both wallets side by side | P2P |
| 08 | Transfer rejected (not enough money or daily limit) | P2P |
| 09 | Receive screen with the QR code | QR |
| 10 | Payer scans the QR and sees the details | QR |
| 11 | QR paid, receiver screen changes to "Paid" | QR |
| 12 | Paying the same QR again or an expired QR is refused | QR |
| 13 | Payment history with all transaction types | History |
| 14 | History filtered by type | History |
| 15 | `pytest` output, all tests passed | Testing |

## 7. Things that could go wrong

| Risk | What we do about it |
| --- | --- |
| The camera QR scanner does not work on some laptops | Upload an image or paste the QR text as a backup |
| Stripe keys or the webhook forwarding do not work on a laptop, or there is no internet at the demo | Use the mock gateway, it has the same interface: just do not set `STRIPE_SECRET_KEY` |
| React is new for most of us | React Quick Start in week 1, simple components, only React Router as extra library, Member 4 helps |
| Changing the Week 5 app breaks the Week 5 endpoints | The Week 5 tests run with every change, the old state is in the git tag `week5-submission` |
| Two people change the same file and get merge conflicts | Split by feature, small commits, pull before you start working |
| Someone gets sick or has exams | Everyone pushes at least every two days, so the others can continue |
| The demo breaks during screenshots | Reset script and a fixed set of demo users and balances |

## 8. Things we simplify on purpose

- No real login. You pick a demo user, like the fixed token in Week 5.
- No real card processing. Stripe only in test mode with test cards, or the mock gateway.
- One currency per wallet (EUR for the demo), no currency exchange.
- No real KYC. We reuse the customers from Week 5 and assume they are verified.
- The fraud rule is the same simple velocity rule as in Week 5.

## 9. How we work with git

- `main` always runs. Nobody pushes broken code to `main`.
- One branch per task, for example `feature/p2p-transfer` or `fix/qr-expiry`.
- Short commit messages that say what changed, for example `add QR expiry check`.
- Before merging, one other person runs it and reads the code.
- `finnova.db`, `__pycache__/`, `node_modules/`, `dist/` and `.DS_Store` are not committed.
- Stripe keys are never committed. Everyone uses their own test keys as environment variables.
