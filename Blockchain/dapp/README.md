# FinNova Bank DApp

A decentralized banking app for FinNova Bank. It is a React web page that talks
to the **FinNovaBank smart contract** from Lab 10 (`../contracts/FinNovaBank.sol`)
through **ethers.js** and **MetaMask**. There is no server: the page reads
the blockchain and MetaMask signs every transaction.

| Feature | How it works |
| --- | --- |
| **Connect wallet** | `eth_requestAccounts` opens MetaMask. The DApp follows account and network changes in MetaMask, offers to switch to (or add) the Ganache network, and has a Disconnect button |
| **Deposit** | Calls `deposit()` with the amount as the transaction value. ETH moves from the MetaMask wallet into the bank |
| **Transfer** | Calls `transfer(to, amount)` to another blockchain address. The address and the amount are checked before MetaMask opens |
| **Check balance** | Calls `checkBalance()` from the connected account. Also shows the ETH in the wallet, the bank's total deposits and the ETH the contract holds. Refreshed every 4 seconds and with the **Check balance** button |
| **Transaction history** | Reads the contract's `Deposited`, `Withdrawn` and `Transferred` events for the account. Only successful transactions emit events, so the list shows completed transactions only, newest first, with time, block and transaction hash |
| Withdraw (extra) | Calls `withdraw(amount)`, the contract's fourth operation |

Errors are shown in plain words: "You rejected the request in MetaMask", or the
contract's own reason, for example "The contract refused: Insufficient balance".

## Files

| File | What it is |
| --- | --- |
| `src/App.jsx` | Screens: MetaMask missing, connect, wrong network, then the dashboard |
| `src/useWallet.js` | MetaMask connection (React hook): account, network, connect, switch network, disconnect |
| `src/Dashboard.jsx` | Balances, the deposit, transfer and withdraw forms, transaction status, history |
| `src/bank.js` | All blockchain reads and helpers (balances, history from events, amounts, error messages). No React, so the tests use it too |
| `src/contract/FinNovaBank.json` | ABI and bytecode, compiled from `../contracts/FinNovaBank.sol` by `npm run compile` |
| `scripts/compile.mjs` | Compiles the contract with solc 0.8.26, EVM version paris (the Remix settings) |
| `scripts/deploy.mjs` | Deploys the contract and writes its address to `public/deployment.json` |
| `test/bank.test.mjs` | Tests against a real Ganache chain started by the test (`npm test`) |

## Run it

You need Node.js 18 or newer, Chrome (or another browser) with the
[MetaMask](https://metamask.io/download/) extension, and three terminals.

```bash
cd Blockchain/dapp
npm install
```

**Terminal 1: the local blockchain.** Leave it running.

```bash
npm run chain
```

This is Ganache with chain ID 1337 on `http://127.0.0.1:8545`, with the same 10
accounts (1000 ETH each) every time. It keeps the chain in `.ganache-db/`, so
the contract and the history survive a restart. Delete that folder for a new,
empty chain. A warning that "µWS is not compatible with your Node.js build" is
harmless.

**Terminal 2: deploy the contract.**

```bash
npm run deploy
```

Customer A (Ganache account 0) deploys FinNovaBank. On a new chain the address is
always `0xe78A0F7E598Cc8b0Bb87894B0F60dD2a88d6a8Ab`. Running it again keeps the
existing contract; `npm run deploy -- --force` deploys a new one.

**Terminal 3: the DApp.**

```bash
npm run dev
```

Open **http://localhost:5174**.

### MetaMask setup (once)

1. **Network.** Click **Connect MetaMask** in the DApp. If MetaMask is on another
   network, the DApp shows **Switch to Ganache Local**, which adds the network to
   MetaMask (you approve it). Or add it by hand: **Networks → Add a network → Add
   a network manually**, name `Ganache Local`, RPC URL `http://127.0.0.1:8545`,
   chain ID `1337`, currency symbol `ETH`.
2. **Accounts.** In MetaMask: **Account menu → Add account or hardware wallet →
   Import account**, and paste these Ganache private keys (also printed by
   `npm run chain`). Rename them `Customer A` and `Customer B`.

   | Account | Address | Private key |
   | --- | --- | --- |
   | Customer A (0) | `0x90F8bf6A479f320ead074411a4B0e7944Ea8c9C1` | `0x4f3edf983ac636a65a842ce7c78d9aa706d3b113bce9c46f30d7d21715b23b1d` |
   | Customer B (1) | `0xFFcf8FDEE72ac11b5c542428B35EEF5769C409f0` | `0x6cbed15c793ce57650b9877cf6fa156fbef513c4e6134f022a85b1ffdd59b2a1` |

   ⚠️ These are Ganache's public test keys. Everyone knows them: never use them on
   a real network.

The DApp names these two accounts **Customer A** and **Customer B** and offers
them as quick receivers in the Transfer form.

### Deployed with Remix instead?

If you deployed FinNovaBank from Remix (Injected Provider - MetaMask, on Ganache),
the DApp says the contract is not deployed. Paste the address from Remix into
the box on that screen. The DApp remembers it for this browser.

## Demo for the screenshots

| # | Step | What it shows |
| --- | --- | --- |
| 1 | Open http://localhost:5174 | Connect screen |
| 2 | **Connect MetaMask**, choose Customer A, **Connect** | MetaMask connection request |
| 3 | | Dashboard: Customer A connected on Ganache Local, bank balance 0, no transactions |
| 4 | Deposit `5`, click **Deposit** | MetaMask asks to confirm: 5 ETH to the contract |
| 5 | Confirm | "Confirmed in block …", bank balance 5 ETH, wallet about 995 ETH, history: Deposit +5 |
| 6 | Transfer: click **Customer B**, amount `1.5`, **Transfer**, confirm | Transfer 1.5 ETH to Customer B confirmed, bank balance 3.5 ETH |
| 7 | Click **Check balance** | checkBalance() = 3.5 ETH, total deposits 5 ETH |
| 8 | (Optional) Withdraw `1`, confirm | Withdrawal, wallet goes up by 1 ETH |
| 9 | Scroll to **Transaction history** | All completed transactions with time, block and hash |
| 10 | Switch to Customer B in MetaMask | The DApp follows: balance 1.5 ETH, history shows "Transfer in from Customer A" |
| 11 | (Optional) Transfer `100` | The form refuses: "Insufficient balance" (nothing is sent) |

## Screenshots

In `screenshots/` (2940 × 1522 px, full Retina resolution), taken in Chrome with
MetaMask (side panel) on the local Ganache chain, as Customer A.

| # | File | Shows |
| --- | --- | --- |
| 1 | `01-connect-screen.png` | The DApp before connecting: **Connect MetaMask** |
| 2 | `02-metamask-connect-request.png` | MetaMask asks to connect localhost (wallet connection) |
| 3 | `03-wallet-connected.png` | Connected: Customer A on Ganache Local 1337, bank balance 0 ETH, wallet 999.999 ETH |
| 4 | `04-deposit-metamask-confirm.png` | Deposit 5 ETH: MetaMask transaction request (Ganache Local, to the contract, amount 5 ETH) |
| 5 | `05-deposit-confirmed.png` | Deposit confirmed in block 2: bank balance 5 ETH, total deposits 5 ETH |
| 6 | `06-transfer-metamask-confirm.png` | Transfer 1.5 ETH to Customer B: MetaMask confirmation (it shows "Unknown" because `transfer(address,uint256)` looks like a token transfer to MetaMask) |
| 7 | `07-transfer-confirmed-check-balance.png` | Transfer confirmed in block 3, **Check balance**: checkBalance() = 3.5 ETH |
| 8 | `08-transaction-history.png` | Transaction history: Transfer out −1.5 ETH to Customer B, Deposit +5 ETH, with time, block and hash |

## Tests

```bash
npm test
```

8 tests run against a Ganache chain that the test starts itself: amount parsing
and formatting, deployment (and reuse of an existing deployment), deposit,
withdraw and transfer with the balances and the history after each one, refused
transactions with the contract's reason (`Insufficient balance`,
`Cannot transfer to yourself`), and the message for a request rejected in
MetaMask. The UI was also checked in a browser with every operation.

## Linked to the FinNova Wallet

The FinNova Wallet app (`Wallet/`) uses this contract too: on its **Blockchain**
page a customer moves EUR from the wallet to their balance in this contract and
back. The wallet uses Ganache account (9), shown here as **FinNova Wallet**, as
its operator account. Keep `npm run chain` running and the contract deployed
(`public/deployment.json`), the API reads the address from there. See
`Wallet/README.md`, section "Blockchain link".

## Troubleshooting

- **"Nonce too high" or a stuck transaction in MetaMask** after you deleted
  `.ganache-db/`: MetaMask remembers the old chain. In MetaMask, **Settings →
  Advanced → Clear activity tab data**.
- **"The FinNova Bank contract is not deployed"**: Ganache was started with a new
  database. Run `npm run deploy` and reload the page.
- **Nothing happens when you click Connect**: MetaMask may already have a
  request open. Click the MetaMask icon in the browser toolbar.
- **Port 5174 is in use**: Vite takes the next free port and prints it.
