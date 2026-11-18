# Payment flows (sequence diagrams)

Three sequence diagrams for the main wallet flows. They are written in Mermaid,
so GitHub draws them directly. In VS Code you need a Mermaid preview extension.

The top-up flow is built in week 1 (backend and gateway). P2P and QR are the plan for week 2, so the
endpoint names there can still change.

## 1. Top-up with a card (Stripe test mode or mock gateway)

The important rule: the wallet is credited **only** when the signed webhook
says the payment succeeded, never because the browser says so. Stripe and the
mock gateway have the same interface, so the flow is the same for both.

```mermaid
sequenceDiagram
    autonumber
    actor C as Customer (React app)
    participant W as FinNova API (Flask)
    participant G as Stripe Checkout / mock gateway
    participant DB as finnova.db

    C->>W: POST /api/v1/wallets/{id}/topups {amount}
    W->>W: check wallet is ACTIVE, currency, max 1000.00
    W->>G: create_checkout(topupId, walletId, amount, return URL)
    G-->>W: session ID, checkoutUrl
    W->>DB: gateway_payments: CREATED
    W-->>C: 201 {topupId, checkoutUrl}

    C->>G: open checkoutUrl, type the test card
    G->>G: check the card

    alt card declined (0002, 9995)
        G->>W: POST /gateway/webhook (payment failed) + signature
        W->>DB: failed try in the history, top-up stays CREATED
        G-->>C: "card declined", try another card
    else card OK (4242)
        G->>W: POST /gateway/webhook (payment succeeded) + signature
        W->>W: check signature (max 5 min old), amount and wallet match
        W->>DB: one DB transaction: SUCCEEDED, balance + amount, TOPUP COMPLETED
        W-->>G: 200 {received: true}
        G-->>C: redirect to /app/dashboard?wallet=...&topup=...
        C->>W: GET /wallets/{id} and GET /topups/{topupId}
        W-->>C: new balance, "Top-up succeeded"
    end
```

Every webhook event ID is saved in `gateway_events`. If the gateway sends the
same event again, it is answered with `200 duplicate` and not booked twice. If
the customer cancels, or the Stripe session expires after 35 minutes, the
top-up becomes `FAILED` and no money moves.

## 2. P2P transfer (week 2)

```mermaid
sequenceDiagram
    autonumber
    actor A as Sender (Alex)
    participant W as FinNova API (Flask)
    participant DB as finnova.db
    actor M as Receiver (Maya)

    A->>W: GET /api/v1/wallets/lookup?to=maya.kovacs@finnova.example
    W-->>A: {walletId, ownerName: Maya Kovacs} for the confirm screen
    A->>W: POST /api/v1/transfers + Idempotency-Key {fromWalletId, to, amount, note}
    W->>DB: same Idempotency-Key used before?
    alt key already used
        W-->>A: 200 first result (or 409 if the body is different)
    else new key
        W->>DB: find receiver by wallet ID, phone or e-mail
        W->>W: not own wallet, same currency
        W->>W: risk check: balance, daily limit, fraud rule
        alt approved
            W->>DB: one DB transaction: debit Alex, credit Maya, P2P_OUT + P2P_IN, transfer COMPLETED
            W-->>A: 201 COMPLETED
        else rejected
            W->>DB: transfer REJECTED with the reason (no money moves)
            W-->>A: 201 REJECTED {rejectionReason}
        end
    end
    M->>W: GET /api/v1/wallets/{id} (dashboard checks every 5 s)
    W-->>M: new balance
```

## 3. QR payment (week 2)

```mermaid
sequenceDiagram
    autonumber
    actor R as Receiver (Maya)
    participant W as FinNova API (Flask)
    participant DB as finnova.db
    actor P as Payer (Alex)

    R->>W: POST /api/v1/qr-payments {amount, note}
    W->>DB: qr_requests: PENDING, expires in 10 min
    W->>W: sign the QR content (HMAC)
    W-->>R: 201 {qrId, QR image}
    loop every few seconds
        R->>W: GET /api/v1/qr-payments/{qrId}
        W-->>R: PENDING
    end

    P->>P: scan the QR (camera, upload or paste)
    P->>W: POST /api/v1/qr-payments/verify {qrContent}
    W->>W: check signature, still PENDING, not expired
    W-->>P: receiver name, amount, note (confirm screen)
    P->>W: POST /api/v1/qr-payments/{qrId}/pay + Idempotency-Key {payerWalletId, qrContent}
    W->>W: check signature, not expired, still PENDING, not own wallet
    W->>W: risk check (same as P2P)
    alt approved
        W->>DB: one DB transaction: debit payer, credit receiver, QR_PAY + QR_RECEIVE, QR PAID
        W-->>P: 201 PAID
    else refused or rejected
        W-->>P: error (expired, already paid, wrong signature) or REJECTED with reason (QR stays PENDING)
    end

    R->>W: GET /api/v1/qr-payments/{qrId}
    W-->>R: PAID, page shows "Paid"
```

## 4. Wallet ↔ blockchain (FinNova Bank contract)

```mermaid
sequenceDiagram
    actor C as Customer (wallet app)
    participant M as MetaMask
    participant W as FinNova API
    participant DB as Database
    participant G as Ganache (FinNova Bank contract)

    Note over C,G: Link the address (once)
    C->>M: eth_requestAccounts
    M-->>C: 0xCustomer
    C->>W: POST /wallets/{id}/chain-link/challenge {address}
    W->>DB: save message with a one-time nonce (10 min)
    W-->>C: message
    C->>M: personal_sign(message)
    M-->>C: signature
    C->>W: POST /wallets/{id}/chain-link {address, signature}
    W->>W: recover signer == address, challenge not expired, used once
    W->>DB: chain_links (wallet, address)

    Note over C,G: Wallet → blockchain
    C->>W: POST /wallets/{id}/chain/withdraw + Idempotency-Key {20.00 EUR}
    W->>W: linked, EUR, ACTIVE, risk check
    W->>DB: debit 20.00 EUR, move PENDING
    W->>G: operator: transfer(0xCustomer, 0.01 ETH) (deposit a float first if low)
    alt mined
        W->>DB: move COMPLETED + tx hash, CHAIN_OUT line
        W-->>C: 201 COMPLETED
    else failed
        W->>DB: money back, move FAILED, CHAIN_OUT line FAILED
        W-->>C: 502 OPERATOR_TX_FAILED
    end

    Note over C,G: Blockchain → wallet
    C->>M: transfer(operator, 0.005 ETH)
    M->>G: signed transaction
    G-->>C: tx hash, mined
    C->>W: POST /wallets/{id}/chain/deposit {txHash}
    W->>G: get the receipt
    W->>W: successful, FinNova contract, Transferred to operator from the linked address, hash not used
    W->>DB: one DB transaction: credit 10.00 EUR, move COMPLETED, CHAIN_IN line
    W-->>C: 201 COMPLETED
```
