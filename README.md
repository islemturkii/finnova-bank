# FinNova Bank

Digital banking and payments platform built as a team project for the Fintech course at ELTE (Budapest), autumn 2026.

FinNova Bank combines a REST banking API, a digital wallet with card top-ups and peer-to-peer payments, signed QR payments, a link to an Ethereum smart contract, and an AI assistant, deployed to AWS with automated testing and deployment.

## My contribution

I developed the core of the platform:

- **Banking API** in Python and Flask: customers, accounts, the wallet, transfers and transaction history, documented with OpenAPI and Swagger UI
- **Payments**: card top-ups through Stripe test mode or a mock gateway, with signed webhooks and protection against double booking
- **Peer-to-peer transfers and QR payments**: risk checks, idempotent requests, HMAC-signed QR codes with expiry
- **Blockchain link**: connecting customer wallets to the FinNova Bank smart contract with web3.py, plus a React and MetaMask frontend
- **Cloud deployment**: Docker, AWS Elastic Beanstalk, Neon PostgreSQL and a GitHub Actions pipeline that tests and deploys every change
- **Reliability fixes**: safe concurrent account creation and customer registration, and 64-bit monetary amounts in PostgreSQL
- **Automated tests** for the API, wallet, transfers, QR payments, history, blockchain link and deployment

## Security highlights

- Webhooks are rejected if the signature is missing, wrong, replayed or older than five minutes
- Each payment event is booked once, so a repeated webhook cannot add money twice
- The browser can never credit a wallet directly; only a verified gateway event can
- QR codes are signed on the server, so a changed amount, wallet or expiry is refused
- Secrets are read from environment variables, and production refuses to start with demo secrets

## Tech stack

Python, Flask, SQLite, PostgreSQL, web3.py, React, Vite, ethers.js, MetaMask, Stripe, Docker, AWS Elastic Beanstalk, GitHub Actions, pytest

## Repository layout

| Folder | Contents |
| --- | --- |
| `API/` | Flask application, domain rules, database layer, payment gateways, QR payments, blockchain link and tests |
| `Wallet/frontend/src/` | React wallet app: dashboard, top-up, send, receive, QR payment, history, blockchain and assistant pages |
| `Wallet/README.md` | Detailed run guide, design choices and demo steps |
| `DEPLOYMENT.md` | Cloud architecture and deployment guide |

## Running the tests

```bash
cd API
python -m pytest
```
