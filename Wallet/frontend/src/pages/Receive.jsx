import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { api, formatDateTime, formatMoney, parseAmount, useWallet, walletPath } from "../api.js";
import { AmountInput, Field, PageHeader, RequireWallet, useWalletParam } from "../components.jsx";

const POLL_MS = 3000;

// Receive with QR: amount and note -> the QR code shows up -> the page waits until it is paid
export default function Receive() {
  const walletId = useWalletParam();
  const [params, setParams] = useSearchParams();
  const qrId = params.get("qr"); // in the URL, so a reload keeps the QR code
  const { wallet, error: loadError, reload } = useWallet(walletId);

  const [amount, setAmount] = useState("");
  const [note, setNote] = useState("");
  const [request, setRequest] = useState(null);
  const [secondsLeft, setSecondsLeft] = useState(0);
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);

  function showQr(id) {
    setParams(id ? { wallet: walletId, qr: id } : { wallet: walletId });
  }

  async function create(event) {
    event.preventDefault();
    const value = parseAmount(amount);
    if (!value) return setError("Enter an amount above 0, for example 12.50.");
    setBusy(true);
    setError(null);
    try {
      const created = await api("POST", "/qr-payments", {
        walletId,
        amount: { amount: value, currency: wallet.balance.currency },
        note: note.trim() || undefined,
      });
      setRequest(created);
      setSecondsLeft(created.secondsLeft);
      showQr(created.qrId);
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }

  // ask the server every 3 seconds until the code is paid, expired or cancelled
  useEffect(() => {
    if (!qrId) {
      setRequest(null);
      return undefined;
    }
    let stopped = false;
    let timer = null;
    async function check() {
      try {
        const data = await api("GET", `/qr-payments/${encodeURIComponent(qrId)}`);
        if (stopped) return;
        setRequest(data);
        setSecondsLeft(data.secondsLeft);
        setError(null);
        if (data.status === "PENDING") {
          timer = setTimeout(check, POLL_MS);
        } else if (data.status === "PAID") {
          reload(); // the new balance
        }
      } catch (e) {
        if (stopped) return;
        setError(e.message);
        timer = setTimeout(check, POLL_MS);
      }
    }
    check();
    return () => {
      stopped = true;
      clearTimeout(timer);
    };
  }, [qrId, reload]);

  // the countdown on the screen. The server's secondsLeft corrects it at every check.
  useEffect(() => {
    if (request?.status !== "PENDING") return undefined;
    const timer = setInterval(() => setSecondsLeft((s) => Math.max(0, s - 1)), 1000);
    return () => clearInterval(timer);
  }, [request?.status]);

  async function cancel() {
    setBusy(true);
    try {
      setRequest(await api("POST", `/qr-payments/${encodeURIComponent(qrId)}/cancel`));
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }

  function newCode() {
    setAmount("");
    setNote("");
    setError(null);
    showQr(null);
  }

  return (
    <RequireWallet walletId={walletId}>
      <PageHeader title="Receive with QR" walletId={walletId} wallet={wallet} />
      {(error || loadError) && <div className="message error">{error || loadError}</div>}

      {!qrId && wallet && (
        <form className="card" onSubmit={create}>
          <Field label="Amount you want to receive">
            <AmountInput
              value={amount}
              onChange={setAmount}
              currency={wallet.balance.currency}
              autoFocus
              quickAmounts={["5", "12.50", "20"]}
            />
          </Field>
          <Field label="Note (optional)" hint="The payer sees it before paying">
            <input
              type="text"
              value={note}
              maxLength={140}
              onChange={(e) => setNote(e.target.value)}
              placeholder="Concert ticket"
            />
          </Field>
          <button className="primary" type="submit" disabled={busy}>
            {busy ? "Making the QR code..." : "Show QR code"}
          </button>
        </form>
      )}

      {qrId && request && (
        <QrCard
          request={request}
          secondsLeft={secondsLeft}
          busy={busy}
          onCancel={cancel}
          onNew={newCode}
          walletId={walletId}
        />
      )}
    </RequireWallet>
  );
}

function QrCard({ request, secondsLeft, busy, onCancel, onNew, walletId }) {
  const [copied, setCopied] = useState(false);
  const amount = formatMoney(request.amount);

  if (request.status === "PAID") {
    return (
      <div className="card result ok">
        <div className="result-icon">✓</div>
        <h2>Paid</h2>
        <p>
          <b>{request.paidBy.name}</b> paid you {amount}
        </p>
        <p className="muted">
          {request.note} · {formatDateTime(request.paidAt)} · {request.qrId}
        </p>
        <div className="button-row">
          <button className="secondary" onClick={onNew}>
            New QR code
          </button>
          <Link className="button primary" to={walletPath("/dashboard", walletId)}>
            Back to the dashboard
          </Link>
        </div>
      </div>
    );
  }

  if (request.status !== "PENDING") {
    const text = request.status === "EXPIRED" ? "This QR code has expired." : "You cancelled this QR code.";
    return (
      <div className="card result rejected">
        <div className="result-icon">✕</div>
        <h2>{request.status === "EXPIRED" ? "Expired" : "Cancelled"}</h2>
        <p>
          {text} Nobody paid the {amount}.
        </p>
        <button className="primary" onClick={onNew}>
          New QR code
        </button>
      </div>
    );
  }

  async function copy() {
    try {
      await navigator.clipboard.writeText(request.qrContent);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      // the clipboard is not allowed, the text is still there to select by hand
    }
  }

  const minutes = Math.floor(secondsLeft / 60);
  const seconds = String(secondsLeft % 60).padStart(2, "0");

  return (
    <div className="card qr-card">
      <div className="qr-amount">{amount}</div>
      <div className="muted">{request.note}</div>
      <img className="qr-image" src={request.qrImage} alt={`QR code to pay ${amount}`} />
      <div className="waiting">
        <span className="spinner" aria-hidden="true" /> Waiting for the payment...
      </div>
      <div className={`countdown ${secondsLeft < 60 ? "soon" : ""}`}>
        Valid for {minutes}:{seconds}
      </div>

      <details className="qr-text">
        <summary>Camera does not work? Copy the code as text</summary>
        <code>{request.qrContent}</code>
        <button type="button" className="chip" onClick={copy}>
          {copied ? "Copied" : "Copy"}
        </button>
      </details>

      <button className="secondary" onClick={onCancel} disabled={busy}>
        Cancel this QR code
      </button>
    </div>
  );
}
