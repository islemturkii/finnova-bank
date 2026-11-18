# FinNova Wallet

Digital wallet and payment app for FinNova Bank (Fintech course, ELTE). The plan
for the three weeks is in [`PLAN.md`](PLAN.md).

The wallet is a new bounded context in the **existing Flask app** in `API/`.
This folder has the React frontend and the project documents.

| File / folder | What it is |
| --- | --- |
| `API/app.py` | Flask server: Week 5 endpoints plus the Wallet context (wallets, top-up, webhook, P2P transfers, QR payments, history) |
| `API/gateway.py` | Card gateways: `StripeGateway` (test mode) and `MockGateway`, same interface |
| `API/qr.py` | QR codes: our signed `FNQR` text format and the PNG image |
| `API/chain.py` | Blockchain link: `LocalChain` (Ganache with web3.py) and `FakeChain` (tests), same interface |
| `API/mock_checkout.html` | Checkout page of the mock gateway |
| `API/domain.py`, `API/database.py` | Business rules and tables, now with the wallet tables |
| `API/reset_demo.py` | Puts the demo data back to the start (`python reset_demo.py`) |
| `API/test_*.py` | Tests: `test_api.py` (Week 5), `test_wallet.py` (wallet, top-up, gateways), `test_transfers.py`, `test_qr.py`, `test_history.py`, `test_chain.py` (blockchain link) |
| `API/openapi.yaml` | API specification with the new endpoints (Swagger UI at `/docs`) |
| `Wallet/frontend/` | React app (Vite, React Router) |
| `Wallet/docs/flows.md` | Sequence diagrams for top-up, P2P and QR payment |
| `Wallet/docs/qr-format.md` | QR payment standards and our QR content format |

The Week 5 submission as it was handed in is kept in git: `git checkout week5-submission`.

## How to run it

You need Python 3.10+ and Node.js 20+.

**1. Backend** (terminal 1)

```bash
cd API
python3 -m venv .venv            # once. On macOS check python3 --version, the system one can be 3.9
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python app.py
```

Swagger UI: **http://localhost:8000/docs**. Click **Authorize** and enter `finnova-demo-token`.

**2. Frontend** (terminal 2)

```bash
cd Wallet/frontend
npm install
npm run dev
```

App: **http://localhost:5173/app/**. Pick a demo user and the dashboard shows the
balance. The dev server sends `/api`, `/gateway` and `/mock-gateway` to Flask.

For the demo you can also build the app once (`npm run build`), then Flask serves
it at **http://localhost:8000/app/** and you only need terminal 1.

The database file `API/finnova.db` is created on the first start. To put the
demo balances back to the start (before a demo or the screenshots), run
`python reset_demo.py` in `API/`. The server can keep running. An old Week 5
`finnova.db` also works: the wallet tables and demo wallets are added on the next start.

**3. Tests**

```bash
cd API
pytest -v
```

The tests always use the mock gateway and never call Stripe, so they work without internet.

## Card gateway: Stripe test mode or mock

Without any settings the server uses the **mock gateway**. It works like Stripe
Checkout: the top-up returns a `checkoutUrl`, the customer pays on the mock
checkout page, and the mock gateway calls our webhook with a signed event.

To use **Stripe in test mode**:

1. Make a free Stripe account and stay in test mode. Copy the secret key
   `sk_test_...` from Developers → API keys. Never use a live key, the server
   refuses keys that do not start with `sk_test_`.
2. Install the [Stripe CLI](https://docs.stripe.com/stripe-cli), run `stripe login`, then:
   ```bash
   stripe listen --forward-to localhost:8000/gateway/webhook
   ```
   It prints a webhook secret `whsec_...`. Keep this terminal open.
3. Start the backend with both values:
   ```bash
   # macOS / Linux
   STRIPE_SECRET_KEY=sk_test_... STRIPE_WEBHOOK_SECRET=whsec_... python app.py
   # Windows PowerShell
   $env:STRIPE_SECRET_KEY="sk_test_..."; $env:STRIPE_WEBHOOK_SECRET="whsec_..."; python app.py
   ```
   The start message says `Card gateway: stripe`.

Do not commit the keys.

| Test card | Result |
| --- | --- |
| 4242 4242 4242 4242 | Payment succeeds |
| 4000 0000 0000 0002 | Card declined |
| 4000 0000 0000 9995 | Insufficient funds on the card |

Any expiry date in the future (for example `12/30`) and any 3 digit CVC work.

## Demo data

| User | Customer | Wallet | Balance |
| --- | --- | --- | --- |
| Alex Demo | `CUS-DEMO0001` (same as Week 5) | `WAL-DEMO0001` | 250.00 EUR |
| Maya Kovacs | `CUS-DEMO0002` | `WAL-DEMO0002` | 40.00 EUR |
| Ben Nagy | `CUS-DEMO0003` | no wallet yet, use him to try `POST /wallets` | |

Every wallet has a daily limit of 1000.00 EUR. A customer made with `POST /customers` can get a wallet too.

## Top-up in Swagger (mock gateway)

| # | Endpoint | What to do | Result |
| --- | --- | --- | --- |
| 1 | `POST /wallets/{walletId}/topups` | `WAL-DEMO0001`, amount `20.00 EUR` | `201`, status `CREATED` with a `checkoutUrl` |
| 2 | Open the `checkoutUrl` in the browser | Pay with 4242 4242 4242 4242 | "Payment succeeded", back to the dashboard |
| 3 | `GET /wallets/{walletId}` | `WAL-DEMO0001` | balance `270.00` |

Instead of step 2 you can copy the ID at the end of the `checkoutUrl` and use
`POST /mock-gateway/checkout/{intentId}/pay` in Swagger.

## Demo in the browser (two windows)

Run `python reset_demo.py`, then open **two browser windows side by side** at
http://localhost:5173/app/ (or `:8000/app/` after `npm run build`). Pick **Alex** in
the left one and **Maya** in the right one. The dashboards check the balance every 5 s.

| # | Who | What to do | What you see |
| --- | --- | --- | --- |
| 1 | Alex | **Top up** → 20 EUR → card 4242 4242 4242 4242, 12/30, 123 | Back on the dashboard: "Top-up of 20.00 EUR succeeded", 270.00 |
| 2 | Alex | **Top up** again with 4000 0000 0000 0002 | "Card declined", balance unchanged. Cancel to go back |
| 3 | Alex | **Send** → click "Maya: maya.kovacs@finnova.example" → 10 → note → Continue | Confirm screen with Maya's name |
| 4 | Alex | **Send 10.00 EUR** | "Money sent". Maya's window shows 50.00 within 5 s |
| 5 | Maya | **Send** 500 EUR to Alex | "Transfer rejected: not enough money", nothing moves |
| 6 | Maya | **Receive with QR** → 12.50 → "Concert ticket" → Show QR code | QR code, "Waiting for the payment", countdown from 10:00 |
| 7 | Alex | **Pay with QR** → Camera, hold Maya's screen (or a phone photo of it) in front of the camera | Confirm screen: Maya Kovacs, 12.50 EUR, Concert ticket |
| 8 | Alex | **Pay 12.50 EUR** | "Paid". Maya's window changes to "Paid" by itself |
| 9 | Alex | Paste the same code again (Paste text tab) | "This QR code was already paid" |
| 10 | Both | **History** → filter "QR payment", "Sent", status "Rejected" | Every line with type, other person, note, date and status |

No camera? On Maya's page open "Camera does not work? Copy the code as text" and
use **Paste text**, or take a screenshot of the QR code and use **Upload image**.

Browsers only allow the camera on `localhost` or `https`. So the camera works on
the laptop that runs the app, but not on a phone that opens `http://<laptop IP>:5173`.
For a phone, use **Upload image** with a photo of the QR code.

## Blockchain link (wallet ↔ DApp)

The wallet is linked to the FinNova Bank smart contract of the Lab 11 DApp
(`Blockchain/dapp`). The **Blockchain** page of the wallet (dashboard →
Blockchain) has three parts:

1. **Link your Ethereum address.** Connect MetaMask and sign a short message.
   The API sends a message with a one-time nonce
   (`POST /wallets/{id}/chain-link/challenge`), MetaMask signs it with
   `personal_sign`, and the API recovers the signer from the signature
   (`POST /wallets/{id}/chain-link`). No transaction, no gas.
2. **Wallet → blockchain** (`POST /wallets/{id}/chain/withdraw`). The wallet is
   debited in EUR after the usual risk check, and the FinNova operator account
   calls `transfer(customer, amount)` in the contract. The ETH shows up in the
   customer's balance in the DApp. If the chain transaction fails, the money
   goes back to the wallet.
3. **Blockchain → wallet** (`POST /wallets/{id}/chain/deposit`). The customer
   calls `transfer(operator, amount)` with MetaMask from the page. The page sends
   the transaction hash to the API, which reads the receipt from the chain,
   checks the `Transferred` event (FinNova contract, from the linked address,
   to the operator) and credits EUR, once per transaction hash. A transfer that
   was sent but not credited (for example the page was closed) is listed under
   **Not credited yet** with a button to credit it. Only transfers made after
   the address was linked count, so after `python reset_demo.py` the old
   transfers on the chain cannot be credited a second time.

The moves show up in the history as **To blockchain** (`CHAIN_OUT`) and **From
blockchain** (`CHAIN_IN`) with the transaction hash, and in the DApp as
transfers from or to **FinNova Wallet**.

**Run it.** Start Ganache and deploy the contract (in `Blockchain/dapp`:
`npm run chain`, then `npm run deploy`), then the API and the wallet as above.
The API reads the contract address from `Blockchain/dapp/public/deployment.json`.
MetaMask needs the Ganache network and the test accounts, the same as for the
DApp (see `Blockchain/dapp/README.md`). After `git pull`, run
`pip install -r requirements.txt` again (web3.py is new) and `npm install` in
`Wallet/frontend` (ethers.js is new).

| Setting | Default | What it is |
| --- | --- | --- |
| `FINNOVA_CHAIN` | `on` (`off` in production) | `off` switches the link off, the page then says so |
| `FINNOVA_CHAIN_RPC` | `http://127.0.0.1:8545` | The node (Ganache) |
| `FINNOVA_CHAIN_ID` | `1337` | The chain, also the key in `deployment.json` |
| `FINNOVA_BANK_CONTRACT` | from `deployment.json` | The contract address, e.g. one deployed with Remix |
| `FINNOVA_CHAIN_OPERATOR_KEY` | Ganache account 9 | The operator's private key (public test key, refused in production) |
| `FINNOVA_ETH_EUR_RATE` | `2000` | EUR for 1 ETH (fixed demo rate, no market price) |

**Demo.** Alex (`WAL-DEMO0001`) links Customer A of the DApp
(`0x90F8…c9C1`): **Connect MetaMask and link**, sign. Send 20 EUR to the
blockchain: the balance goes from 250.00 to 230.00 EUR, and the DApp (Customer
A) shows +0.01 ETH from FinNova Wallet. Then **Blockchain → wallet**, 0.005 ETH,
confirm in MetaMask: the wallet gets +10.00 EUR.

## Screenshots

In `screenshots/` (2940 × 1522 px), taken in Chrome on a MacBook with the mock
card gateway, following the demo above (Alex pays, Maya receives):

| # | File | Shows |
| --- | --- | --- |
| 1 | `01-pick-demo-user.png` | Pick a demo user (no real login in the demo) |
| 2 | `02-dashboard-alex.png` | Alex's dashboard: balance 250.00 EUR, daily limit, actions, owner details |
| 3 | `03-topup-amount.png` | Top up 20 EUR, with the test cards |
| 4 | `04-topup-mock-checkout.png` | Mock card checkout (test mode) with card 4242 4242 4242 4242 |
| 5 | `05-topup-succeeded.png` | Back on the dashboard: "Top-up of 20.00 EUR succeeded", balance 270.00 EUR |
| 6 | `06-topup-card-declined.png` | Card 4000 0000 0000 0002: "Your card was declined", nothing is credited |
| 7 | `07-send-confirm.png` | Send 10.00 EUR to Maya by e-mail: confirm screen with her name and wallet |
| 8 | `08-send-money-sent.png` | "Money sent", transfer COMPLETED |
| 9 | `09-send-rejected-not-enough-money.png` | Maya tries to send 500 EUR: "Transfer rejected", not enough money |
| 10 | `10-receive-with-qr.png` | Maya: QR code for 12.50 EUR "Concert ticket", waiting, valid for 10 minutes |
| 11 | `11-pay-with-qr-confirm.png` | Alex: scanned code (Paste text), confirm screen: Maya, 12.50 EUR, time left |
| 12 | `12-pay-with-qr-paid.png` | "Paid" |
| 13 | `13-qr-already-paid.png` | The same code again: "This QR code was already paid" |
| 14 | `14-history-alex.png` | Alex's history: QR payment, sent, declined top-up, top-ups, with filters |
| 15 | `15-history-maya.png` | Maya's history: QR received, rejected transfer, received, opening balance |

## P2P transfer and QR payment in Swagger

| Endpoint | What to do |
| --- | --- |
| `POST /transfers` | `fromWalletId: WAL-DEMO0001`, `to: maya.kovacs@finnova.example` (or `+36301234567`, or `WAL-DEMO0002`), amount `10.00 EUR`. Header `Idempotency-Key`: any text of 8 to 64 characters. Send the same key again: `200` and the money moves only once |
| `POST /qr-payments` | `walletId: WAL-DEMO0002`, amount `12.50 EUR`. Copy `qrContent` from the answer |
| `POST /qr-payments/{qrId}/pay` | `payerWalletId: WAL-DEMO0001` and the `qrContent`. Change the amount inside the text: `422 INVALID_QR_SIGNATURE`. Pay a second time: `409 QR_ALREADY_PAID` |
| `GET /wallets/{walletId}/transactions` | `WAL-DEMO0001`, try `type=P2P_OUT,QR_PAY` or `from=2026-11-01` |

## Week 1 status (19 to 25 October)

| Task from the plan | Status |
| --- | --- |
| Repo, branch, `.gitignore`, `requirements.txt`, React project | Done. Branch `feature/wallet-week1` |
| Node.js and React Quick Start for everyone | **Open**, everyone |
| Agree on the plan, names in section 4 | **Open**, for the meeting |
| Diagrams for top-up, P2P and QR | Done, `docs/flows.md` |
| Wallet context in the existing Flask app, Week 5 state tagged | Done. The 21 Week 5 tests still pass |
| Tables `wallets` and `wallet_transactions`, two demo wallets | Done |
| `POST /wallets` and `GET /wallets/{id}` | Done, in Swagger and tested |
| `gateway.py`: Stripe test mode and mock gateway | Done. The Stripe part is tested with fake signed events. A real test-mode run needs a Stripe account (still open) |
| Webhook with signature check, top-up credits the wallet | Done, a declined card changes nothing |
| React project, layout and dashboard | Done, the dashboard shows the real balance, refreshes every 5 s and shows the result after a checkout |
| QR format note | Done, `docs/qr-format.md` |

## Week 2 and 3 status

| Task from the plan | Status |
| --- | --- |
| `POST /transfers` with risk check, idempotency, one DB transaction | Done, rejected transfers are saved with the reason |
| Receiver by wallet ID, phone or e-mail | Done, plus `GET /wallets/lookup` for the confirm screen |
| `POST /qr-payments`: signed payload, QR PNG with `qrcode` | Done, format from `docs/qr-format.md` |
| `POST /qr-payments/{id}/pay` with expiry and "only once" | Done, plus `verify` (check a scanned code) and `cancel` |
| `GET /wallets/{id}/transactions` with type, date filter and pages | Done, also a status filter |
| React pages: top-up, send, receive with QR, pay with QR, history | Done, also work on a phone-sized screen |
| Tests for transfers, QR and history, with the error cases | Done, 139 tests in total |
| OpenAPI for the new endpoints | Done, with examples |
| Reset script | Done, `python reset_demo.py` |
| Stripe test on two laptops, screenshots, final check on Mac and Windows | **Open** |

## Design choices

- **Wallet in the existing app.** One Flask app, one database, one `openapi.yaml`.
  The wallet uses the real Week 5 customers, so P2P can find a receiver by phone
  or e-mail in week 2.
- **The wallet is only credited by the webhook.** `POST /topups` only creates a
  checkout. The money is added when the gateway's signed webhook says the payment
  succeeded. The browser can never add money by itself.
- **One interface for two gateways.** `StripeGateway` and `MockGateway` both have
  `create_checkout()` and `parse_webhook()`. `parse_webhook()` checks the
  signature and turns the gateway's own event into the same small event
  (`succeeded`, `attempt_failed` or `failed`), so the webhook route in `app.py`
  is the same for both.
- **Signed webhooks.** Stripe signs with `Stripe-Signature`, the mock with
  `Mock-Gateway-Signature` in the same format (`t=<time>,v1=<HMAC-SHA256>`). We
  refuse a missing or wrong signature, a changed body and a signature older than
  5 minutes. The amount and the wallet in the event must match the top-up.
- **Every event is booked once.** Event IDs are saved in `gateway_events`, so a
  webhook that arrives twice does not add money twice.
- **Declined card = try again.** Like on Stripe, a declined card keeps the
  checkout open. The failed try is saved as a `TOPUP` line with status `FAILED`
  (for the history), and the top-up only becomes `FAILED` when it is cancelled
  or expires.
- **Mock webhook in the same process.** Stripe calls our webhook over the
  internet. The mock gateway runs inside our Flask app, so it calls the webhook
  with Flask's internal client, but still through the real route and signature check.
- **Opening balance as a transaction.** The demo balance is a `TOPUP` line too,
  so the history always adds up to the balance.
- **Limits.** One top-up is at most 1000.00 EUR, a `FROZEN` wallet cannot be
  topped up, one wallet per customer and currency.
- **One text field for the receiver.** `to` can be a wallet ID, a phone number or
  an e-mail, the server finds out which. For a phone or an e-mail it takes the
  customer's wallet in the sender's currency. Phone numbers are not unique in the
  customers table, so if two customers share one we ask for the e-mail instead.
- **Same risk check as Week 5.** Balance, daily limit (money sent today) and the
  velocity fraud rule, calculated from the wallet history. A rejected transfer
  or QR payment is saved with the reason and shows up as `REJECTED` in the
  sender's history, but does not use up the daily limit.
- **One database transaction per payment.** The debit, the credit, both history
  lines and the transfer (or QR status) are written together under `BEGIN
  IMMEDIATE`, so two payments cannot spend the same money and nothing is half
  booked. The `CHECK (balance_cents >= 0)` in the table is a second safety net.
- **Signed QR codes.** The QR text has an HMAC-SHA256 signature (secret only on the
  server, `FINNOVA_QR_SECRET`). A changed amount, wallet or expiry is refused. The
  payer's page asks the server (`POST /qr-payments/verify`) who gets the money
  before showing the confirm screen. A rejected QR payment keeps the code open, so
  the payer can top up and try again within the 10 minutes.
- **Idempotency in the app.** The Send and Pay pages make one `Idempotency-Key`
  for each confirm screen, so a double click or a retry cannot pay twice.
- **Blockchain: the chain is checked, not the browser.** The wallet is only
  credited after the API has read the transaction from the chain itself: the
  browser only sends the hash. An address is linked with a signed one-time
  nonce, so nobody can link (and claim transfers from) an address that is not
  theirs. Each transaction hash is credited once (`UNIQUE` in `chain_moves`).
- **Blockchain: reserve, send, then book.** For wallet → blockchain the money is
  reserved in one DB transaction, the chain call happens without holding the
  database lock, and a second DB transaction books the result (or gives the
  money back). Amounts are converted at a fixed rate and rounded down, wei is
  stored as text because it does not fit in BIGINT.
- **Blockchain: an operator float.** The contract has no "mint", so FinNova's
  operator account keeps a float of its own ETH inside the contract and tops it
  up (10 ETH at a time) when it is too low. The contract itself is unchanged.
- **Frontend dependencies pinned.** Exact versions in `package.json`, and
  `npm audit` reports 0 vulnerabilities. We use React Router 7 because the
  security fixes are only in version 7.
