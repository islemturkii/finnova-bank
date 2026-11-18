import { useCallback, useEffect, useState } from "react";
import { formatEther, getAddress, isAddress } from "ethers";
import {
  KNOWN_ACCOUNTS,
  accountName,
  bankContract,
  errorMessage,
  formatEth,
  loadBalances,
  loadHistory,
  parseAmount,
  shortAddress,
} from "./bank.js";
import { AddressLabel, Avatar, formatTime } from "./components.jsx";

const REFRESH_MS = 4000;

// EIP-1193 error 4100: the account or method is not authorized for this site
const isUnauthorized = (e) => [e?.code, e?.error?.code, e?.info?.error?.code].includes(4100);
const storageKey = (chainId) => `finnova-dapp.contract.${chainId}`;

function savedAddress(chainId) {
  try {
    return localStorage.getItem(storageKey(chainId));
  } catch {
    return null;
  }
}

export default function Dashboard({ provider, account, chainId, deployment }) {
  // the address from npm run deploy, or one the user entered (deployed with Remix)
  const [address, setAddress] = useState(() => deployment?.address ?? savedAddress(chainId));
  const [contractOk, setContractOk] = useState(null);
  const [balances, setBalances] = useState(null);
  const [history, setHistory] = useState(null);
  const [checkedAt, setCheckedAt] = useState(null);
  const [loadError, setLoadError] = useState(null);
  const [tx, setTx] = useState(null);

  useEffect(() => {
    if (!address) return setContractOk(false);
    let cancelled = false;
    provider
      .getCode(address)
      .then((code) => !cancelled && setContractOk(code !== "0x"))
      .catch(() => !cancelled && setContractOk(false));
    return () => {
      cancelled = true;
    };
  }, [provider, address]);

  const refresh = useCallback(async () => {
    try {
      const fromBlock = address === deployment?.address ? deployment.blockNumber : 0;
      const [b, h] = await Promise.all([
        loadBalances(address, provider, account),
        loadHistory(bankContract(address, provider), provider, account, fromBlock),
      ]);
      setBalances(b);
      setHistory(h);
      setCheckedAt(new Date());
      setLoadError(null);
    } catch (e) {
      setLoadError(errorMessage(e));
    }
  }, [address, provider, account, deployment]);

  useEffect(() => {
    if (!contractOk) return;
    refresh();
    const timer = setInterval(refresh, REFRESH_MS);
    return () => clearInterval(timer);
  }, [contractOk, refresh]);

  /** Send a transaction through MetaMask and follow it until it is in a block. */
  async function send(label, makeTx) {
    setTx({ state: "wallet", label });
    try {
      const signer = await provider.getSigner(account);
      let response;
      try {
        response = await makeTx(bankContract(address, signer));
      } catch (e) {
        if (!isUnauthorized(e)) throw e;
        // MetaMask was switched to this network from inside MetaMask, so the site has
        // no permission for it yet: ask for it (MetaMask shows a prompt), then try again
        await window.ethereum.request({ method: "wallet_requestPermissions", params: [{ eth_accounts: {} }] });
        response = await makeTx(bankContract(address, await provider.getSigner(account)));
      }
      setTx({ state: "pending", label, hash: response.hash });
      const receipt = await response.wait();
      setTx({ state: "done", label, hash: receipt.hash, block: receipt.blockNumber });
      await refresh();
      return true;
    } catch (e) {
      setTx({ state: "error", label, message: errorMessage(e) });
      return false;
    }
  }

  if (contractOk === null) return <p className="muted">Looking for the contract…</p>;
  if (!contractOk) {
    return (
      <NotDeployed
        chainId={chainId}
        address={address}
        onAddress={(a) => {
          try {
            localStorage.setItem(storageKey(chainId), a);
          } catch {
            // private mode: keep it for this visit only
          }
          setContractOk(null);
          setAddress(a);
        }}
      />
    );
  }

  const busy = tx?.state === "wallet" || tx?.state === "pending";
  const name = accountName(account);

  return (
    <>
      <div className="greeting">
        <Avatar address={account} size={44} />
        <div>
          <h1>{name ? `Hello, ${name}` : "Hello"}</h1>
          <code className="muted">{account}</code>
        </div>
      </div>

      <section className="balance-card">
        <div>
          <div className="label">Bank balance · checkBalance()</div>
          <div className="amount">{balances ? formatEth(balances.bank) : "…"} <span>ETH</span></div>
          <div className="sub">
            In your MetaMask wallet: <b>{balances ? formatEth(balances.wallet) : "…"} ETH</b>
          </div>
        </div>
        <div className="balance-side">
          <button className="ghost" onClick={refresh}>
            Check balance
          </button>
          <div className="sub">{checkedAt ? `Checked at ${checkedAt.toLocaleTimeString("en-GB")}` : ""}</div>
        </div>
        <dl className="contract-facts">
          <dt>Contract</dt>
          <dd>
            <code title={address}>{address}</code>
          </dd>
          <dt>Total deposits</dt>
          <dd>{balances ? formatEth(balances.totalDeposits) : "…"} ETH</dd>
          <dt>ETH held by contract</dt>
          <dd>{balances ? formatEth(balances.contractBalance) : "…"} ETH</dd>
        </dl>
      </section>

      {loadError && <p className="error">Could not read the contract: {loadError}</p>}
      <TxStatus tx={tx} onClose={() => setTx(null)} />

      <section className="actions">
        <DepositForm balances={balances} busy={busy} send={send} />
        <TransferForm balances={balances} busy={busy} send={send} account={account} />
        <WithdrawForm balances={balances} busy={busy} send={send} />
      </section>

      <History history={history} />
    </>
  );
}

/* ---------- forms ---------- */

function AmountField({ value, onChange, presets, max, onMax }) {
  return (
    <>
      <div className="amount-input">
        <input
          inputMode="decimal"
          placeholder="0.0"
          value={value}
          onChange={(e) => onChange(e.target.value)}
          aria-label="Amount in ETH"
        />
        <span>ETH</span>
      </div>
      <div className="chips">
        {presets.map((p) => (
          <button type="button" key={p} className="chip" onClick={() => onChange(p)}>
            {p}
          </button>
        ))}
        {max != null && max > 0n && (
          <button type="button" className="chip" onClick={onMax}>
            All ({formatEth(max)})
          </button>
        )}
      </div>
    </>
  );
}

function useForm(check) {
  const [error, setError] = useState(null);
  function validate(...args) {
    try {
      const result = check(...args);
      setError(null);
      return result;
    } catch (e) {
      setError(e.message);
      return null;
    }
  }
  return [error, validate, setError];
}

function DepositForm({ balances, busy, send }) {
  const [amount, setAmount] = useState("");
  const [error, validate] = useForm(() => {
    const wei = parseAmount(amount);
    if (balances && wei >= balances.wallet) throw new Error("Not enough ETH in your wallet (gas is paid too)");
    return wei;
  });

  async function submit(e) {
    e.preventDefault();
    const wei = validate();
    if (wei == null) return;
    const ok = await send(`Deposit ${formatEth(wei)} ETH`, (c) => c.deposit({ value: wei }));
    if (ok) setAmount("");
  }

  return (
    <form className="card action" onSubmit={submit}>
      <h2>Deposit</h2>
      <p className="muted">Move ETH from your MetaMask wallet into your FinNova Bank account.</p>
      <AmountField value={amount} onChange={setAmount} presets={["0.5", "1", "5"]} />
      {error && <p className="error">{error}</p>}
      <button className="primary" disabled={busy}>
        Deposit
      </button>
    </form>
  );
}

function TransferForm({ balances, busy, send, account }) {
  const [to, setTo] = useState("");
  const [amount, setAmount] = useState("");
  const [error, validate] = useForm(() => {
    const receiver = to.trim();
    if (!isAddress(receiver)) throw new Error("Enter a valid address (0x followed by 40 hex characters)");
    if (receiver.toLowerCase() === account.toLowerCase()) throw new Error("You cannot transfer to yourself");
    const wei = parseAmount(amount);
    if (balances && wei > balances.bank) throw new Error(`Insufficient balance: you have ${formatEth(balances.bank)} ETH in the bank`);
    return { receiver, wei };
  });

  async function submit(e) {
    e.preventDefault();
    const v = validate();
    if (!v) return;
    const label = `Transfer ${formatEth(v.wei)} ETH to ${accountName(v.receiver) ?? shortAddress(v.receiver)}`;
    const ok = await send(label, (c) => c.transfer(v.receiver, v.wei));
    if (ok) setAmount("");
  }

  const others = Object.keys(KNOWN_ACCOUNTS).filter((a) => a !== account.toLowerCase());

  return (
    <form className="card action" onSubmit={submit}>
      <h2>Transfer</h2>
      <p className="muted">Send money from your bank balance to another blockchain address.</p>
      <input
        className="address-input"
        placeholder="Receiver address 0x…"
        value={to}
        onChange={(e) => setTo(e.target.value)}
        spellCheck={false}
        aria-label="Receiver address"
      />
      <div className="chips">
        {others.map((a) => (
          <button type="button" key={a} className="chip" onClick={() => setTo(getAddress(a))}>
            {KNOWN_ACCOUNTS[a]}
          </button>
        ))}
      </div>
      <AmountField
        value={amount}
        onChange={setAmount}
        presets={["0.5", "1.5"]}
        max={balances?.bank}
        onMax={() => setAmount(formatFull(balances.bank))}
      />
      {error && <p className="error">{error}</p>}
      <button className="primary" disabled={busy}>
        Transfer
      </button>
    </form>
  );
}

function WithdrawForm({ balances, busy, send }) {
  const [amount, setAmount] = useState("");
  const [error, validate] = useForm(() => {
    const wei = parseAmount(amount);
    if (balances && wei > balances.bank) throw new Error(`Insufficient balance: you have ${formatEth(balances.bank)} ETH in the bank`);
    return wei;
  });

  async function submit(e) {
    e.preventDefault();
    const wei = validate();
    if (wei == null) return;
    const ok = await send(`Withdraw ${formatEth(wei)} ETH`, (c) => c.withdraw(wei));
    if (ok) setAmount("");
  }

  return (
    <form className="card action" onSubmit={submit}>
      <h2>Withdraw</h2>
      <p className="muted">Take ETH out of the bank, back to your MetaMask wallet.</p>
      <AmountField
        value={amount}
        onChange={setAmount}
        presets={["1"]}
        max={balances?.bank}
        onMax={() => setAmount(formatFull(balances.bank))}
      />
      {error && <p className="error">{error}</p>}
      <button className="primary secondary" disabled={busy}>
        Withdraw
      </button>
    </form>
  );
}

// all decimals, for the "All" button (formatEth rounds to 4 decimals)
function formatFull(wei) {
  return formatEther(wei).replace(/\.0$/, "");
}

/* ---------- transaction status ---------- */

function TxStatus({ tx, onClose }) {
  if (!tx) return null;
  const text = {
    wallet: "Confirm the transaction in MetaMask…",
    pending: "Sent. Waiting for the transaction to be mined…",
    done: `Confirmed in block ${tx.block}.`,
    error: tx.message,
  }[tx.state];
  return (
    <div className={`tx-status ${tx.state}`} role="status">
      <span className="tx-icon" aria-hidden="true">
        {tx.state === "done" ? "✓" : tx.state === "error" ? "!" : <span className="spinner" />}
      </span>
      <div>
        <b>{tx.label}</b>
        <div>{text}</div>
        {tx.hash && <code className="hash">{tx.hash}</code>}
      </div>
      {(tx.state === "done" || tx.state === "error") && (
        <button className="link-button" onClick={onClose} aria-label="Close">
          ✕
        </button>
      )}
    </div>
  );
}

/* ---------- history ---------- */

const SIGN = { Deposit: "+", "Transfer in": "+", Withdrawal: "−", "Transfer out": "−" };
const KIND = { Deposit: "in", "Transfer in": "in", Withdrawal: "out", "Transfer out": "out" };

function History({ history }) {
  return (
    <section className="card history">
      <div className="card-title">
        <h2>Transaction history</h2>
        <span className="muted">
          {history ? `${history.length} completed transaction${history.length === 1 ? "" : "s"}` : "Loading…"} · from the
          contract's events
        </span>
      </div>
      {history && history.length === 0 && (
        <p className="muted empty">No transactions yet. Make a deposit to start.</p>
      )}
      {history && history.length > 0 && (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Type</th>
                <th className="num">Amount</th>
                <th>From / to</th>
                <th>Time</th>
                <th className="num">Block</th>
                <th>Transaction hash</th>
              </tr>
            </thead>
            <tbody>
              {history.map((r) => (
                <tr key={r.id}>
                  <td>
                    <span className={`type ${KIND[r.type]}`}>{r.type}</span>
                  </td>
                  <td className={`num amount-cell ${KIND[r.type]}`}>
                    {SIGN[r.type]}
                    {formatEth(r.amount)} ETH
                  </td>
                  <td>
                    {r.counterparty ? (
                      <>
                        <span className="muted">{r.type === "Transfer out" ? "to " : "from "}</span>
                        <AddressLabel address={r.counterparty} />
                      </>
                    ) : (
                      <span className="muted">{r.type === "Deposit" ? "from your wallet" : "to your wallet"}</span>
                    )}
                  </td>
                  <td className="nowrap">{formatTime(r.timestamp)}</td>
                  <td className="num">{r.blockNumber}</td>
                  <td>
                    <code title={r.txHash}>{`${r.txHash.slice(0, 10)}…${r.txHash.slice(-6)}`}</code>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

/* ---------- contract not found ---------- */

function NotDeployed({ chainId, address, onAddress }) {
  const [value, setValue] = useState("");
  const [error, setError] = useState(null);
  return (
    <section className="intro card">
      <h1>The FinNova Bank contract is not deployed</h1>
      <p>
        {address ? (
          <>
            There is no contract at <code>{address}</code> on chain {chainId}. Ganache was probably started with a
            new database.
          </>
        ) : (
          <>No FinNovaBank contract is known on chain {chainId} yet.</>
        )}{" "}
        Deploy it from the <code>Blockchain/dapp</code> folder, then reload this page:
      </p>
      <pre>npm run deploy</pre>
      <p className="muted">Or, if you deployed it with Remix, paste its address:</p>
      <form
        className="row"
        onSubmit={(e) => {
          e.preventDefault();
          if (!isAddress(value.trim())) return setError("This is not a valid address");
          onAddress(value.trim());
        }}
      >
        <input className="address-input" placeholder="0x…" value={value} onChange={(e) => setValue(e.target.value)} />
        <button className="primary">Use this contract</button>
      </form>
      {error && <p className="error">{error}</p>}
    </section>
  );
}
