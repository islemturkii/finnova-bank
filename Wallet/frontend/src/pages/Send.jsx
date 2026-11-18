import { useState } from "react";
import { Link } from "react-router";
import {
  REJECTION_TEXT,
  api,
  formatMoney,
  newIdempotencyKey,
  parseAmount,
  useWallet,
  walletPath,
} from "../api.js";
import { AmountInput, Field, OtherDemoUsers, PageHeader, RequireWallet, useWalletParam } from "../components.jsx";

// Send money: receiver, amount and note -> confirm screen -> result
export default function Send() {
  const walletId = useWalletParam();
  const { wallet, error: loadError, reload } = useWallet(walletId);

  const [step, setStep] = useState("form"); // form, confirm, result
  const [to, setTo] = useState("");
  const [amount, setAmount] = useState("");
  const [note, setNote] = useState("");
  const [receiver, setReceiver] = useState(null);
  const [key, setKey] = useState(null);
  const [transfer, setTransfer] = useState(null);
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);

  const currency = wallet?.balance.currency ?? "EUR";

  async function review(event) {
    event.preventDefault();
    setError(null);
    if (!to.trim()) return setError("Enter who gets the money: a wallet ID, a phone number or an e-mail.");
    if (!parseAmount(amount)) return setError("Enter an amount above 0, for example 10 or 12.50.");
    setBusy(true);
    try {
      // find the receiver, so the confirm screen can show the name
      const found = await api("GET", `/wallets/lookup?${new URLSearchParams({ to: to.trim(), currency })}`);
      if (found.walletId === walletId) {
        setError("This is your own wallet. You cannot send money to yourself.");
      } else {
        setReceiver(found);
        setKey(newIdempotencyKey()); // one key for this transfer, also if "Send" is clicked twice
        setStep("confirm");
      }
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }

  async function send() {
    setBusy(true);
    setError(null);
    try {
      const result = await api(
        "POST",
        "/transfers",
        {
          fromWalletId: walletId,
          to: receiver.walletId,
          amount: { amount: parseAmount(amount), currency },
          note: note.trim() || undefined,
        },
        { "Idempotency-Key": key }
      );
      setTransfer(result);
      setStep("result");
      reload();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }

  function startAgain() {
    setStep("form");
    setTo("");
    setAmount("");
    setNote("");
    setReceiver(null);
    setTransfer(null);
    setError(null);
  }

  return (
    <RequireWallet walletId={walletId}>
      <PageHeader title="Send money" walletId={walletId} wallet={wallet} />
      {(error || loadError) && <div className="message error">{error || loadError}</div>}

      {step === "form" && wallet && (
        <form className="card" onSubmit={review}>
          <Field label="To" hint="Wallet ID, phone number (+36...) or e-mail">
            <input
              type="text"
              value={to}
              onChange={(e) => setTo(e.target.value)}
              placeholder="maya.kovacs@finnova.example"
              autoFocus
            />
          </Field>
          <OtherDemoUsers walletId={walletId} onPick={setTo} />
          <Field label="Amount">
            <AmountInput value={amount} onChange={setAmount} currency={currency} quickAmounts={["5", "10", "25"]} />
          </Field>
          <Field label="Note (optional)">
            <input
              type="text"
              value={note}
              maxLength={140}
              onChange={(e) => setNote(e.target.value)}
              placeholder="Pizza on Friday"
            />
          </Field>
          <button className="primary" type="submit" disabled={busy}>
            {busy ? "Looking for the receiver..." : "Continue"}
          </button>
        </form>
      )}

      {step === "confirm" && receiver && (
        <div className="card">
          <h2>Please check the payment</h2>
          <dl className="summary">
            <dt>To</dt>
            <dd>
              <b>{receiver.ownerName}</b>
              <br />
              <span className="muted">Wallet {receiver.walletId}</span>
            </dd>
            <dt>Amount</dt>
            <dd className="big">{formatMoney({ amount: parseAmount(amount), currency })}</dd>
            <dt>Note</dt>
            <dd>{note.trim() || "P2P transfer"}</dd>
            <dt>From</dt>
            <dd>
              {wallet?.ownerName}, balance {wallet && formatMoney(wallet.balance)}
            </dd>
          </dl>
          <div className="button-row">
            <button className="secondary" onClick={() => setStep("form")} disabled={busy}>
              Change
            </button>
            <button className="primary" onClick={send} disabled={busy}>
              {busy ? "Sending..." : `Send ${formatMoney({ amount: parseAmount(amount), currency })}`}
            </button>
          </div>
        </div>
      )}

      {step === "result" && transfer && (
        <TransferResult transfer={transfer} walletId={walletId} onAgain={startAgain} />
      )}
    </RequireWallet>
  );
}

function TransferResult({ transfer, walletId, onAgain }) {
  const ok = transfer.status === "COMPLETED";
  return (
    <div className={`card result ${ok ? "ok" : "rejected"}`}>
      <div className="result-icon">{ok ? "✓" : "✕"}</div>
      <h2>{ok ? "Money sent" : "Transfer rejected"}</h2>
      <p>
        {formatMoney(transfer.amount)} to <b>{transfer.to.name}</b>
      </p>
      {!ok && (
        <p className="message error">
          {REJECTION_TEXT[transfer.rejectionReason] || transfer.rejectionReason} No money was sent.
        </p>
      )}
      <p className="muted">
        Transfer {transfer.transferId} · {transfer.status}
      </p>
      <div className="button-row">
        <button className="secondary" onClick={onAgain}>
          Send more
        </button>
        <Link className="button primary" to={walletPath("/dashboard", walletId)}>
          Back to the dashboard
        </Link>
      </div>
    </div>
  );
}
