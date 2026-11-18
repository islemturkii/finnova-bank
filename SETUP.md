# FinNova Bank: setup and run guide

The project builds parts of a digital bank, FinNova Bank, week by week.

| Folder / file | What it is |
| --- | --- |
| `FinNova_Customer_Journey_BPMN.pdf` | Customer journey in BPMN |
| `API/` | Week 5: REST API (Flask, OpenAPI, Swagger, tests). Since the wallet project also the wallet backend and the card gateways (Stripe test mode / mock) |
| `Wallet/` | Digital wallet and payment app: React frontend, plan and docs. See `Wallet/PLAN.md` and `Wallet/README.md` (how to run) |
| `Assistant/` | AI financial assistant (RAG): FinNova policy documents, LangChain, ChromaDB and Qwen3 4B Instruct in Ollama. Answers questions with sources in the API (`POST /api/v1/assistant/ask`) and on the **Ask FinNova** page of the wallet. See `Assistant/README.md` |
| `DEPLOYMENT.md` | Cloud deployment: the API on AWS Elastic Beanstalk with a Neon PostgreSQL database, CI/CD with GitHub Actions (`.github/workflows/api-deploy.yml`, `Dockerfile`, `scripts/aws-setup.sh`) |
| `Blockchain/` | Smart contract: Solidity bank contract (deposit, withdraw, transfer, check balance), Remix unit tests, deployment guide with Ganache and MetaMask. `Blockchain/dapp/`: the FinNova Bank DApp (React, ethers.js, MetaMask) on top of the contract. See `Blockchain/README.md` and `Blockchain/dapp/README.md`. The wallet is linked to the same contract (`API/chain.py`, **Blockchain** page of the wallet) |

The Week 5 API as it was submitted is kept in the git tag `week5-submission`.

## What you need to install

| Tool | Version | Needed for | macOS (Homebrew) / download |
| --- | --- | --- | --- |
| Git | any | getting the code | `xcode-select --install` or https://git-scm.com |
| Python | **3.10 or newer** (the macOS system `python3` can be 3.9) | API and AI assistant | `brew install python@3.12` or https://www.python.org/downloads |
| Node.js (with npm) | **20 or newer** | wallet frontend and DApp | `brew install node` or https://nodejs.org |
| Google Chrome + **MetaMask** extension | latest | DApp | https://metamask.io/download |
| Ollama + models `qwen3:4b-instruct`, `nomic-embed-text` | latest | AI assistant (optional) | installed for you by `bash Assistant/setup.sh`, or https://ollama.com/download |
| Stripe CLI | latest | only for Stripe test mode (optional, the mock gateway needs nothing) | `brew install stripe/stripe-cli/stripe` |
| Remix IDE | browser or Desktop | only for the Remix part of the smart contract lab | https://remix.ethereum.org |

Python and npm packages (Flask, LangChain, React, ethers.js, Ganache, ...) are
installed by the commands below, into `API/.venv` and the `node_modules` folders.
Check your versions with `python3 --version` and `node --version`.

## How to run the app (API, wallet and AI assistant)

**Terminal 1: the API** (Flask, port 8000)

```bash
cd API
python3 -m venv .venv            # once
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt  # once
python app.py
```

Swagger UI: http://localhost:8000/docs (click **Authorize**, token `finnova-demo-token`).

**Terminal 2: the wallet** (React, port 5173)

```bash
cd Wallet/frontend
npm install                      # once
npm run dev
```

Open **http://localhost:5173/app/** and pick a demo user. Or run `npm run build`
once and use http://localhost:8000/app/ with only terminal 1.

**AI assistant ("Ask FinNova"), optional.** Run once from the repository folder:

```bash
bash Assistant/setup.sh
```

It installs Ollama if it is missing (it asks first), downloads the two models
(about 3 GB), installs the Python packages into `API/.venv`, builds the vector
store and runs a demo. Restart `python app.py` afterwards. Without it, the app
works and only the assistant page says it is not available.

More: `Wallet/README.md` (demo steps, Stripe test mode) and `Assistant/README.md`.

## How to run the DApp (blockchain)

Three terminals, all in `Blockchain/dapp`:

```bash
cd Blockchain/dapp
npm install                      # once

npm run chain                    # terminal 1: local Ganache blockchain, leave it running
npm run deploy                   # terminal 2: deploys FinNovaBank (once per new chain)
npm run dev                      # terminal 3: the DApp
```

Open **http://localhost:5174** in Chrome with MetaMask and click **Connect
MetaMask**. MetaMask needs the Ganache test accounts once: import the wallet
with Ganache's public test phrase or the private keys of Customer A and B,
listed in `Blockchain/dapp/README.md` (only for this local test chain, never
for real money). The DApp offers to add the **Ganache Local** network (chain
ID 1337) to MetaMask.

More: `Blockchain/dapp/README.md` (MetaMask setup, demo steps, screenshots) and
`Blockchain/README.md` (the contract in Remix).

## Wallet ↔ blockchain

The wallet app and the DApp use the same FinNova Bank contract. On the
**Blockchain** page of the wallet a customer links their MetaMask address (one
signature, no gas) and moves money both ways:

- **Wallet → blockchain**: EUR leave the wallet, the FinNova operator account
  sends the same value in ETH to the customer inside the contract.
- **Blockchain → wallet**: the customer sends ETH to FinNova inside the contract
  with MetaMask, the API checks the transaction on the chain and credits EUR.

Fixed demo rate: 1 ETH = 2,000 EUR. To try it, start the chain and deploy the
contract (`npm run chain` and `npm run deploy` in `Blockchain/dapp`, see above),
then start the API and the wallet as in "How to run the app", open the
dashboard and click **Blockchain**. Without Ganache the rest of the app works
and the page says how to start it. Details: `Wallet/README.md`, section
"Blockchain link".

## Tests

From the repository folder:

```bash
(cd API && .venv/bin/python -m pytest -v)              # API, wallet, blockchain link and assistant endpoints
# the same tests on PostgreSQL (what the cloud uses), e.g. with a local Docker postgres:
(cd API && DATABASE_URL=postgresql://postgres:pg@localhost:55432/finnova .venv/bin/python -m pytest)
(cd Assistant && ../API/.venv/bin/python -m pytest)    # AI assistant (no Ollama needed)
(cd Blockchain/dapp && npm test)                       # DApp against a Ganache chain
```

`API/test_chain.py` uses an in-memory chain. Its last test also runs a real
round trip (wallet → contract → wallet) when Ganache with the deployed contract
is running, otherwise it is skipped.
