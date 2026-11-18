import { useCallback, useEffect, useState } from "react";
import { api, formatDateTime, formatMoney, newIdempotencyKey, parseAmount, REJECTION_TEXT, useWallet } from "../api.js";
import { AmountInput, Field, PageHeader, RequireWallet, useWalletParam } from "../components.jsx";
import {
  connectAccount,
  eurToWei,
  formatEth,
  hasMetaMask,
  metamaskError,
  parseEth,
  sameAddress,
  sendToOperator,
  shortHex,
  signMessage,
  weiToEur,
} from "../metamask.js";

const REFRESH_MS = 5000;

// Blockchain: link the wallet to a MetaMask address, then move money between the
// wallet (EUR) and the FinNova Bank smart contract of the Lab 11 DApp (ETH).
export default function Blockchain() {
  const walletId = useWalletParam();
  const { wallet, reload: reloadWallet } = useWallet(walletId);
  const [config, setConfig] = useState(null);
  const [state, setState] = useState(null);
  const [error, setError] = useState(null);

  const path = `/wallets/${encodeURIComponent(walletId)}`;

  const refresh = useCallback(async () => {
    if (!walletId) return;
    try {
      const [cfg, chainState] = await Promise.all([api("GET", "/chain/config"), api("GET", `${path}/chain`)]);
      setConfig(cfg);
      setState(chainState);
      setError(null);
    } catch (e) {
      setError(e.message);
    }
  }, [walletId, path]);

  useEffect(() => {
    refresh();
    const timer = setInterval(refresh, REFRESH_MS);
    return () => clearInterval(timer);
  }, [refresh]);

  const afterMove = useCallback(async () => {
    await Promise.all([refresh(), reloadWallet()]);
  }, [refresh, reloadWallet]);

  return (
    <RequireWallet walletId={walletId}>
      <PageHeader title="Blockchain" walletId={walletId} wallet={wallet} />
      {error && <div className="message error">{error}</div>}

      {config && !config.enabled && <div className="message info">{config.reason}</div>}
      {config?.enabled && !config.available && <ChainDown reason={config.reason} />}

      {config && state && (
        <>
          <LinkCard config={config} state={state} path={path} onChange={refresh} />
          {state.linked && config.available && wallet && (
            <MoveCard config={config} state={state} wallet={wallet} path={path} onDone={afterMove} />
          )}
          {state.uncredited.length > 0 && <Uncredited items={state.uncredited} path={path} onDone={afterMove} />}
          <Moves moves={state.moves} />
          <About config={config} />
        </>
      )}
    </RequireWallet>
  );
}

function ChainDown({ reason }) {
  return (
    <div className="message error">
      The blockchain is not running: {reason}
      <pre className="code">cd Blockchain/dapp{"\n"}npm run chain     # terminal 1: Ganache{"\n"}npm run deploy    # terminal 2: the contract</pre>
    </div>
  );
}

// --- 1. link a MetaMask address ---------------------------------------------

function LinkCard({ config, state, path, onChange }) {
  const [busy, setBusy] = useState(null);
  const [error, setError] = useState(null);

  async function link() {
    setError(null);
    try {
      setBusy("Connect MetaMask...");
      const address = await connectAccount();
      setBusy("Sign the message in MetaMask...");
      const challenge = await api("POST", `${path}/chain-link/challenge`, { address });
      const signature = await signMessage(challenge.address, challenge.message);
      setBusy("Checking the signature...");
      await api("POST", `${path}/chain-link`, { address: challenge.address, signature });
      await onChange();
    } catch (e) {
      setError(e.status !== undefined ? e.message : metamaskError(e));
    } finally {
      setBusy(null);
    }
  }

  async function unlink() {
    setError(null);
    try {
      await api("DELETE", `${path}/chain-link`);
      await onChange();
    } catch (e) {
      setError(e.message);
    }
  }

  if (!state.linked) {
    return (
      <div className="card">
        <h2>Link your Ethereum address</h2>
        <p className="muted">
          Connect MetaMask and sign a short message. The signature proves that the address is yours. It is not a
          transaction and costs no gas.
        </p>
        {error && <div className="message error">{error}</div>}
        {hasMetaMask() ? (
          <button className="primary" type="button" onClick={link} disabled={Boolean(busy) || !config.enabled}>
            {busy ?? "Connect MetaMask and link"}
          </button>
        ) : (
          <div className="message info">
            MetaMask is not installed in this browser. Install it from metamask.io and import the Ganache test wallet
            (see Blockchain/dapp/README.md).
          </div>
        )}
      </div>
    );
  }

  const balance = state.onChainBalance;
  return (
    <div className="card chain-card">
      <div className="card-title">
        <h2>Linked address</h2>
        <button className="link-button" type="button" onClick={unlink}>
          Unlink
        </button>
      </div>
      {error && <div className="message error">{error}</div>}
      <dl className="details">
        <dt>Address</dt>
        <dd>
          <code>{state.address}</code>
        </dd>
        <dt>Linked</dt>
        <dd>{formatDateTime(state.linkedAt)}</dd>
        <dt>In the contract</dt>
        <dd>
          {balance ? (
            <>
              <b>{formatEth(BigInt(balance.wei))} ETH</b> <span className="muted">≈ {formatMoney(balance.value)}</span>
            </>
          ) : (
            <span className="muted">not available ({state.chainError})</span>
          )}
        </dd>
      </dl>
      <p className="muted">The same balance shows up in the FinNova Bank DApp when this account is connected there.</p>
    </div>
  );
}

// --- 2. move money ----------------------------------------------------------

function MoveCard({ config, state, wallet, path, onDone }) {
  const [tab, setTab] = useState("out");
  return (
    <div className="card">
      <div className="tabs" role="tablist">
        <button type="button" role="tab" aria-selected={tab === "out"} className={`tab ${tab === "out" ? "active" : ""}`}
          onClick={() => setTab("out")}>
          Wallet → blockchain
        </button>
        <button type="button" role="tab" aria-selected={tab === "in"} className={`tab ${tab === "in" ? "active" : ""}`}
          onClick={() => setTab("in")}>
          Blockchain → wallet
        </button>
      </div>
      {tab === "out" ? (
        <ToChain config={config} wallet={wallet} path={path} onDone={onDone} />
      ) : (
        <FromChain config={config} state={state} path={path} onDone={onDone} />
      )}
    </div>
  );
}

function ToChain({ config, wallet, path, onDone }) {
  const [amount, setAmount] = useState("");
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState(null);
  const [key, setKey] = useState(newIdempotencyKey);

  const value = parseAmount(amount);
  const wei = value ? eurToWei(value, config.rate) : null;

  async function send(event) {
    event.preventDefault();
    if (!value) return setResult({ error: "Enter an amount above 0, for example 20." });
    setBusy(true);
    setResult(null);
    try {
      const move = await api("POST", `${path}/chain/withdraw`, { amount: { amount: value, currency: "EUR" } },
        { "Idempotency-Key": key });
      setResult({ move });
      setKey(newIdempotencyKey());
      if (move.status === "COMPLETED") setAmount("");
      await onDone();
    } catch (e) {
      setResult({ error: e.message });
      setKey(newIdempotencyKey());
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={send}>
      <p className="muted">
        The EUR leave your wallet and FinNova sends the same value in ETH to your address inside the FinNova Bank
        contract. No MetaMask confirmation is needed.
      </p>
      <Field label="Amount" hint={wei !== null ? `You get ${formatEth(wei)} ETH` : `Balance ${formatMoney(wallet.balance)}`}>
        <AmountInput value={amount} onChange={setAmount} currency="EUR" quickAmounts={["10", "20", "50"]} />
      </Field>
      <MoveResult result={result} />
      <button className="primary" type="submit" disabled={busy}>
        {busy ? "Sending on the blockchain..." : "Send to blockchain"}
      </button>
    </form>
  );
}

function FromChain({ config, state, path, onDone }) {
  const [amount, setAmount] = useState("");
  const [step, setStep] = useState(null);
  const [result, setResult] = useState(null);

  const wei = parseEth(amount);
  const available = state.onChainBalance ? BigInt(state.onChainBalance.wei) : 0n;

  async function send(event) {
    event.preventDefault();
    if (!wei) return setResult({ error: "Enter an amount in ETH above 0, for example 0.01." });
    if (wei > available) return setResult({ error: `You have ${formatEth(available)} ETH in the contract.` });
    if (!hasMetaMask()) return setResult({ error: "MetaMask is not installed in this browser." });
    setResult(null);
    let txHash = null;
    try {
      setStep("Connect MetaMask...");
      const account = await connectAccount();
      if (!sameAddress(account, state.address)) {
        throw new Error(`MetaMask uses ${shortHex(account)}. Switch to the linked account ${shortHex(state.address)}.`);
      }
      setStep("Confirm the transfer in MetaMask...");
      txHash = await sendToOperator({
        config,
        from: state.address,
        wei,
        onSent: () => setStep("Waiting for the block..."),
      });
      setStep("Crediting your wallet...");
      const move = await api("POST", `${path}/chain/deposit`, { txHash });
      setResult({ move });
      setAmount("");
    } catch (e) {
      const message = e.status !== undefined ? e.message : metamaskError(e);
      // the ETH may already be with FinNova: the transfer is then listed below and can be credited again
      setResult({ error: txHash ? `${message} The transfer ${shortHex(txHash)} is listed below.` : message });
    } finally {
      setStep(null);
      await onDone();
    }
  }

  return (
    <form onSubmit={send}>
      <p className="muted">
        You send ETH from your balance in the contract to FinNova with MetaMask, and FinNova credits your wallet in
        EUR when the transaction is on the chain.
      </p>
      <Field
        label="Amount"
        hint={wei ? `You get ${weiToEur(wei, config.rate)} EUR` : `In the contract: ${formatEth(available)} ETH`}
      >
        <AmountInput value={amount} onChange={setAmount} currency="ETH" quickAmounts={["0.005", "0.01", "0.025"]} />
      </Field>
      <MoveResult result={result} />
      <button className="primary" type="submit" disabled={Boolean(step)}>
        {step ?? "Send with MetaMask"}
      </button>
    </form>
  );
}

function MoveResult({ result }) {
  if (!result) return null;
  if (result.error) return <div className="message error">{result.error}</div>;
  const { move } = result;
  if (move.status === "REJECTED") {
    return (
      <div className="message error">
        Not sent: {REJECTION_TEXT[move.failureReason] ?? move.failureReason} Your balance did not change.
      </div>
    );
  }
  return (
    <div className="message ok">
      {move.direction === "TO_CHAIN"
        ? `Sent ${move.eth} ETH to ${shortHex(move.address)} for ${formatMoney(move.amount)}.`
        : `${formatMoney(move.amount)} added to your wallet for ${move.eth} ETH.`}{" "}
      <span className="muted">Transaction {shortHex(move.txHash)}</span>
    </div>
  );
}

// --- 3. transfers to FinNova that are not credited yet ------------------------

function Uncredited({ items, path, onDone }) {
  const [busy, setBusy] = useState(null);
  const [error, setError] = useState(null);

  async function credit(txHash) {
    setBusy(txHash);
    setError(null);
    try {
      await api("POST", `${path}/chain/deposit`, { txHash });
      await onDone();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(null);
    }
  }

  return (
    <div className="card">
      <h2>Not credited yet</h2>
      <p className="muted">Transfers from your address to FinNova that are not in your wallet yet.</p>
      {error && <div className="message error">{error}</div>}
      <ul className="tx-list">
        {items.map((item) => (
          <li key={item.txHash} className="tx">
            <span className="tx-icon credit" aria-hidden="true">Ξ</span>
            <span className="tx-main">
              <b>{item.eth} ETH</b>
              <span className="muted">
                tx {shortHex(item.txHash)} · block {item.blockNumber}
              </span>
            </span>
            <span className="tx-side">
              <button className="secondary" type="button" disabled={busy === item.txHash}
                onClick={() => credit(item.txHash)}>
                Credit {formatMoney(item.value)}
              </button>
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}

// --- 4. history of the moves ---------------------------------------------------

const MOVE_STATUS = { PENDING: "Sending", FAILED: "Not sent", REJECTED: "Rejected" };

function Moves({ moves }) {
  if (moves.length === 0) return null;
  return (
    <div className="card">
      <h2>Blockchain moves</h2>
      <ul className="tx-list">
        {moves.map((move) => {
          const toChain = move.direction === "TO_CHAIN";
          const done = move.status === "COMPLETED";
          return (
            <li key={move.moveId} className={`tx ${done ? "" : "not-done"}`}>
              <span className={`tx-icon ${toChain ? "debit" : "credit"}`} aria-hidden="true">Ξ</span>
              <span className="tx-main">
                <b>{toChain ? "Wallet → blockchain" : "Blockchain → wallet"}</b>
                <span className="muted">
                  {move.eth} ETH at {move.rate.perEth} EUR/ETH
                  {move.txHash && <> · tx {shortHex(move.txHash)}</>}
                </span>
                <span className="muted">{formatDateTime(move.createdAt)}</span>
              </span>
              <span className="tx-side">
                <span className={`tx-amount ${done ? (toChain ? "debit" : "credit") : ""}`}>
                  {toChain ? "−" : "+"}
                  {formatMoney(move.amount)}
                </span>
                {!done && <span className="tx-status failed">{MOVE_STATUS[move.status] ?? move.status}</span>}
              </span>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

function About({ config }) {
  return (
    <div className="card muted">
      <b>How it works</b> (test network, no real money)
      <dl className="details">
        <dt>Network</dt>
        <dd>{config.network ?? "–"} (chain ID {config.chainId ?? "–"})</dd>
        <dt>Contract</dt>
        <dd>
          <code>{config.contract ?? "not deployed"}</code>
        </dd>
        <dt>FinNova operator</dt>
        <dd>
          <code>{config.operator ?? "–"}</code>
        </dd>
        <dt>Rate</dt>
        <dd>
          1 ETH = {config.rate.perEth} {config.rate.currency} (fixed demo rate)
        </dd>
      </dl>
    </div>
  );
}
