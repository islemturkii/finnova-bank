# FinNova Bank smart contract

A simple bank on the blockchain for FinNova Bank (Fintech course, ELTE). Users
deposit ETH, withdraw it, transfer it to another address and check their
balance. Every operation is a transaction on a local blockchain.

| File / folder | What it is |
| --- | --- |
| `contracts/FinNovaBank.sol` | The smart contract (Solidity ^0.8.20) |
| `tests/FinNovaBank_test.sol` | Unit tests for the Remix "Solidity Unit Testing" plugin (10 tests) |
| `screenshots/` | Screenshots of the deployment and the transactions |
| `dapp/` | **FinNova Bank DApp**: React + ethers.js web interface for this contract with MetaMask: connect wallet, deposit, transfer, check balance, transaction history. See [`dapp/README.md`](dapp/README.md) |

## The contract

| Function | Type | What it does |
| --- | --- | --- |
| `deposit()` | payable transaction | Adds the ETH sent with the transaction (the **VALUE** field) to your balance |
| `withdraw(amount)` | transaction | Sends `amount` wei from your balance back to your wallet |
| `transfer(to, amount)` | transaction | Moves `amount` wei from your balance to the balance of `to`. The ETH stays in the bank |
| `checkBalance()` | view (free call) | Your balance in wei |
| `balanceOf(account)` | view | Balance of any account, to check the receiver of a transfer |
| `totalDeposits()` | view | Sum of all balances |
| `contractBalance()` | view | ETH the contract actually holds. Always equal to `totalDeposits()` |

Every transaction emits an event (`Deposited`, `Withdrawn`, `Transferred`), so
it is visible in the Remix logs and on the chain.

All amounts are in **wei**: 1 ETH = 1 000 000 000 000 000 000 wei (10^18).

| ETH | wei (copy into Remix) |
| --- | --- |
| 1 | `1000000000000000000` |
| 1.5 | `1500000000000000000` |
| 10 | `10000000000000000000` |

### Design choices

- **Balances in a mapping, ETH held by the contract.** `deposit` and `withdraw`
  move real ETH. `transfer` only changes two balances, as an internal bank
  transfer does, so it is cheap and the money stays in the bank.
- **Checks, then effects, then interactions.** `withdraw` lowers the balance
  before it sends the ETH. A receiver that tries to call `withdraw` again while
  it receives the money (reentrancy attack) finds its balance already at zero.
  We tested this with an attacker contract: the attack reverts.
- **Clear error messages.** Invalid operations revert with a reason, for example
  `Insufficient balance`, `Deposit must be more than 0`,
  `Invalid receiver address` and `Cannot transfer to yourself`. A reverted
  transaction changes nothing.
- **No `receive()` function.** ETH sent to the contract without `deposit()` is
  rejected, so there is never money in the bank that belongs to nobody.
- **Solidity 0.8+** checks for overflow and underflow on every calculation.

## 1. Open the contract in Remix

**Option A, recommended: Remix Desktop**

1. Download Remix Desktop from **https://remix.live/desktop**. On a Mac, pick
   `Remix-Desktop-<version>-arm64.dmg` for Apple Silicon (M1 and later) or
   `Remix-Desktop-<version>.dmg` for Intel. Install it like any other app.
2. Open Remix Desktop and open this `Blockchain/` folder (**Open Folder** on the
   home tab, or **File → Open Folder**). The `contracts/` and `tests/` folders
   show up in the File explorer. Remix edits the files in the repository
   directly, so you don't copy or paste anything.

**Option B: Remix in the browser**

1. Go to **https://remix.ethereum.org**.
2. In the **File explorer**, create `contracts/FinNovaBank.sol` and
   `tests/FinNovaBank_test.sol`, then paste in the contents of the two files from
   this folder. Keep the folder names, because the test imports
   `../contracts/FinNovaBank.sol`.

   *Alternative:* share this folder with browser Remix directly. In a terminal,
   go to **this `Blockchain/` folder** and run:

   ```bash
   cd Blockchain        # from the repository root
   npx @remix-project/remixd -s . -u https://remix.ethereum.org
   ```

   Leave it running. Then in Remix choose **Workspaces → Connect to Localhost**
   and click **Connect**. The terminal should say
   `remixd is listening on 127.0.0.1:65520`. The `DeprecationWarning` and the
   yellow `[WARN]` lines are normal. If you see
   `[ERR] No valid shared folder provided`, the path after `-s` does not exist
   from the folder you are in.

## 2. Compile

1. Open the **Solidity compiler** tab (the "S" icon).
2. Choose a compiler version **0.8.20 or newer** (we tested 0.8.26 and 0.8.38).
3. Under **Advanced configurations**, set **EVM version** to **paris**. This is
   needed for Ganache, which does not support the newest EVM opcodes. On Remix VM
   the default works too.
4. Click **Compile FinNovaBank.sol**. A green check mark means it compiled with no
   errors. 📸 *Screenshot 1*

## 3. Run the unit tests

1. Open **Plugin manager** (the plug icon) and activate **Solidity Unit Testing**.
2. Open its tab, select `tests/FinNovaBank_test.sol` and click **Run**.
3. All 10 tests should pass. 📸 *Screenshot 2*

## 4. Start a local blockchain and connect MetaMask

**Option A, recommended: Ganache + MetaMask**

1. Start Ganache in a terminal (Node.js 18+ needed). Leave it running:

   ```bash
   npx ganache --wallet.deterministic --chain.chainId 1337
   ```

   It prints 10 accounts with 1000 ETH each and their private keys, and listens
   on `http://127.0.0.1:8545`. `--wallet.deterministic` gives the same accounts
   every time.
2. In MetaMask, add the network: **Networks → Add a network → Add a network
   manually**:
   - Network name: `Ganache Local`
   - RPC URL: `http://127.0.0.1:8545`
   - Chain ID: `1337`
   - Currency symbol: `ETH`

   If MetaMask already has a "Localhost 8545" network with chain ID 1337, you can
   use that one.
3. Import two accounts: **Account menu → Add account → Import account**, then
   paste the **private keys (0) and (1)** printed by Ganache. Name them
   `Customer A` and `Customer B`. Each shows 1000 ETH.
   ⚠️ These keys are public test keys. Never send real ETH to them.
4. In Remix, open **Deploy & run transactions** and set **Environment** to
   **Injected Provider - MetaMask**. Approve the connection for both accounts in
   MetaMask. Remix should show "Custom (1337) network" and Customer A's address.
   📸 *Screenshot 3*

   **In Remix Desktop:** MetaMask lives in your browser, so when you pick
   **Injected Provider - MetaMask**, Remix Desktop opens your default browser at
   a local page (for example `http://localhost:49589/`). Approve the connection
   there. Every later MetaMask confirmation (deploy, deposit, withdraw,
   transfer) also pops up in that browser window, so keep it open. Use the
   browser where MetaMask is installed as your default browser.

**Option B, simpler: Remix VM.** In **Deploy & run transactions**, set
**Environment** to **Remix VM**. This blockchain runs inside Remix with 15
test accounts, and you need no MetaMask or terminal. You switch accounts with the
**Account** dropdown instead of MetaMask.

## 5. Deploy

1. In **Deploy & run transactions**, with Customer A selected and **FinNovaBank**
   chosen under **Contract**, click **Deploy**. Confirm in MetaMask.
2. The contract appears under **Deployed Contracts** with its address. The Remix
   console shows the transaction with a green check mark. 📸 *Screenshot 4*
3. Fill in the **Deployment record** at the end of this file.

## 6. Demo: run each operation and check the balances

In the deployed contract, orange buttons are transactions (they ask MetaMask to
confirm), red buttons are payable transactions and blue buttons are free calls.
For each transaction, click the line in the Remix console to show the details:
status, from, to, value and the decoded event in **logs**.

| # | Account | Action | Expected result | 📸 |
| --- | --- | --- | --- | --- |
| 1 | A | `checkBalance` | `0` | |
| 2 | A | Set **VALUE** to `5` **Ether**, click `deposit` | Transaction succeeds, `Deposited` event, amount 5 ETH | 5 |
| 3 | A | `checkBalance` | `5000000000000000000` (5 ETH). MetaMask shows about 995 ETH | 6 |
| 4 | A | Set VALUE back to `0`. `withdraw` with `1000000000000000000` | Transaction succeeds, `Withdrawn` event, newBalance 4 ETH. MetaMask goes up by about 1 ETH | 7 |
| 5 | A | `checkBalance` | `4000000000000000000` (4 ETH) | 8 |
| 6 | A | `transfer` with to = Customer B's address, amount = `1500000000000000000` | Transaction succeeds, `Transferred` event | 9 |
| 7 | A | `checkBalance` | `2500000000000000000` (2.5 ETH) | 10 |
| 8 | B | Switch to Customer B in MetaMask (Remix follows). `checkBalance` | `1500000000000000000` (1.5 ETH) | 11 |
| 9 | B | `withdraw` with `10000000000000000000` (10 ETH) | Fails: `revert Insufficient balance`. Remix warns before sending, and you can send it anyway to record the failed transaction | 12 |
| 10 | any | `totalDeposits` and `contractBalance` | Both `4000000000000000000` (2.5 + 1.5 = 4 ETH) | 13 |

Step 9 shows that invalid transactions are rejected and leave every balance
unchanged. To show it, run `checkBalance` for B again: still 1.5 ETH.

## 7. Screenshots

The screenshots in `screenshots/` (2940 × 1520 px, full Retina resolution) were taken in Remix IDE 2.6.11 in Google Chrome on the
**Remix VM** local blockchain, which the assignment allows ("Ganache or Remix VM").
Remix VM Account 2 is **Customer A** and Account 3 is **Customer B**. Each VM
account starts with 100 ETH.

| # | File | Shows | Deliverable |
| --- | --- | --- | --- |
| 1 | `01-compiled.png` | Compiler tab: solc 0.8.26, EVM version paris, green check mark | Smart contract |
| 2 | `02-unit-tests.png` | Solidity Unit Testing: 10 passed, 0 failed | Smart contract |
| 3 | `03-remix-vm-environment.png` | Environment Remix VM, Customer A selected (100 ETH), contract compiled | Local blockchain |
| 4 | `04-deployed.png` | Deployed contract and the deploy transaction (status, contract address, block) | Deployed contract |
| 5a | `05a-deposit-tx.png` | `deposit()` with value 5 ETH: transaction mined, contract balance 5 ETH | Deposit |
| 5b | `05b-deposit-event.png` | The `Deposited` event in the logs (amount 5 ETH, newBalance 5 ETH) | Deposit |
| 6 | `06-balance-after-deposit.png` | A: `checkBalance` = 5 ETH | Balance check |
| 7 | `07-withdraw.png` | `withdraw(1 ETH)`: `Withdrawn` event, newBalance 4 ETH, wallet 94.999 → 95.999 ETH | Withdrawal |
| 8 | `08-balance-after-withdraw.png` | A: `checkBalance` = 4 ETH | Balance check |
| 9 | `09-transfer.png` | `transfer(B, 1.5 ETH)`: `Transferred` event, contract still holds 4 ETH | Transfer |
| 10 | `10-balance-a-after-transfer.png` | A: `checkBalance` = 2.5 ETH | Balance check |
| 11 | `11-balance-b-after-transfer.png` | B: `checkBalance` = 1.5 ETH | Balance check |
| 12 | `12-withdraw-too-much.png` | B: `withdraw(10 ETH)` reverts with `Insufficient balance`, contract still 4 ETH | Validation |
| 13 | `13-totals.png` | `totalDeposits` = `contractBalance` = 4 ETH (2.5 + 1.5) | Balances are consistent |
| 14 | `14-transaction-history.png` | Remix transaction list: deploy, deposit, withdraw, transfer, failed withdraw | All transactions on chain |

## Troubleshooting

- **"Nonce too high" or a transaction stuck in MetaMask after you restart
  Ganache.** Ganache starts a new chain on every restart. In MetaMask, open
  **Settings → Advanced → Clear activity tab data**.
- **Deploy fails with "invalid opcode" on Ganache.** Set the EVM version to
  **paris** in the compiler tab (step 2) and compile again.
- **The contract is gone after you restart Ganache.** That is expected, because
  Ganache keeps the chain in memory. Deploy again. To keep it between restarts,
  add `--database.dbPath ./ganache-db` to the command.
- **Remix asks for VALUE on withdraw.** Set VALUE back to `0` after the deposit.
  `withdraw` and `transfer` are not payable and fail if you send ETH with them.

## Deployment record

| | |
| --- | --- |
| Network | Remix VM (Osaka), Remix IDE 2.6.11 |
| Compiler | solc 0.8.26, EVM version paris, optimization off |
| Contract address | `0xa131AD247055FD2e2aA8b156A11bdEc81b9eAD95` |
| Deployed by (Customer A, VM Account 2) | `0xAb8483F64d9C6d1EcF9b849Ae677dD3315835cb2` |
| Deploy transaction hash | `0x2a874b092d9e2b2efe04692f9cfd5704dfb2e59d3af4fa1992b99b9890b50a28` |
| Customer B (VM Account 3) | `0x4B20993Bc481177ec7E8f571ceCaE8A9e22C02db` |
