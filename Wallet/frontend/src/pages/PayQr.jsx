import { useEffect, useRef, useState } from "react";
import { Link } from "react-router";
import { Html5Qrcode } from "html5-qrcode";
import { REJECTION_TEXT, api, formatMoney, newIdempotencyKey, useWallet, walletPath } from "../api.js";
import { PageHeader, RequireWallet, useWalletParam } from "../components.jsx";

const METHODS = [
  { id: "camera", label: "Camera" },
  { id: "upload", label: "Upload image" },
  { id: "paste", label: "Paste text" },
];

// Pay with QR: scan (camera, image or pasted text) -> the server checks the code
// and says who gets the money -> confirm -> result
export default function PayQr() {
  const walletId = useWalletParam();
  const { wallet, error: loadError, reload } = useWallet(walletId);

  const [method, setMethod] = useState("camera");
  const [content, setContent] = useState(null); // the scanned text
  const [request, setRequest] = useState(null); // the QR request, checked by the server
  const [key, setKey] = useState(null);
  const [payment, setPayment] = useState(null);
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);

  async function scanned(text) {
    setBusy(true);
    setError(null);
    try {
      // only the server knows the secret, so only the server can check the signature
      const checked = await api("POST", "/qr-payments/verify", { qrContent: text });
      if (checked.receiver.walletId === walletId) {
        setError("This is your own QR code. Open the page as the other demo user to pay it.");
        return;
      }
      setContent(text.trim());
      setRequest(checked);
      setKey(newIdempotencyKey());
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }

  async function pay() {
    setBusy(true);
    setError(null);
    try {
      const result = await api(
        "POST",
        `/qr-payments/${encodeURIComponent(request.qrId)}/pay`,
        { payerWalletId: walletId, qrContent: content },
        { "Idempotency-Key": key }
      );
      setPayment(result);
      reload();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }

  function scanAgain() {
    setContent(null);
    setRequest(null);
    setPayment(null);
    setError(null);
  }

  return (
    <RequireWallet walletId={walletId}>
      <PageHeader title="Pay with QR" walletId={walletId} wallet={wallet} />
      {(error || loadError) && <div className="message error">{error || loadError}</div>}

      {!request && (
        <div className="card">
          <div className="tabs" role="tablist">
            {METHODS.map((m) => (
              <button
                key={m.id}
                role="tab"
                aria-selected={method === m.id}
                className={`tab ${method === m.id ? "active" : ""}`}
                onClick={() => {
                  setMethod(m.id);
                  setError(null);
                }}
              >
                {m.label}
              </button>
            ))}
          </div>
          {method === "camera" && <CameraScanner onScan={scanned} onError={setError} />}
          {method === "upload" && <ImageScanner onScan={scanned} onError={setError} busy={busy} />}
          {method === "paste" && <PasteCode onScan={scanned} busy={busy} />}
          {busy && <p className="muted">Checking the QR code...</p>}
        </div>
      )}

      {request && !payment && (
        <div className="card">
          <h2>Please check the payment</h2>
          <dl className="summary">
            <dt>To</dt>
            <dd>
              <b>{request.receiver.name}</b>
              <br />
              <span className="muted">Wallet {request.receiver.walletId}</span>
            </dd>
            <dt>Amount</dt>
            <dd className="big">{formatMoney(request.amount)}</dd>
            <dt>Note</dt>
            <dd>{request.note}</dd>
            <dt>Valid</dt>
            <dd>
              {Math.floor(request.secondsLeft / 60)} more minutes · {request.qrId}
            </dd>
            <dt>From</dt>
            <dd>
              {wallet?.ownerName}, balance {wallet && formatMoney(wallet.balance)}
            </dd>
          </dl>
          <div className="button-row">
            <button className="secondary" onClick={scanAgain} disabled={busy}>
              Scan another code
            </button>
            <button className="primary" onClick={pay} disabled={busy}>
              {busy ? "Paying..." : `Pay ${formatMoney(request.amount)}`}
            </button>
          </div>
        </div>
      )}

      {payment && <PaymentResult payment={payment} walletId={walletId} onAgain={scanAgain} />}
    </RequireWallet>
  );
}

function CameraScanner({ onScan, onError }) {
  const scannerRef = useRef(null);
  const doneRef = useRef(false);
  const [running, setRunning] = useState(false);

  async function stop() {
    const scanner = scannerRef.current;
    scannerRef.current = null;
    setRunning(false);
    if (!scanner) return;
    try {
      if (scanner.isScanning) await scanner.stop();
      scanner.clear();
    } catch {
      // already stopped
    }
  }

  async function start() {
    onError(null);
    doneRef.current = false;
    const scanner = new Html5Qrcode("qr-camera");
    scannerRef.current = scanner;
    try {
      await scanner.start(
        { facingMode: "environment" }, // the back camera on a phone, any camera on a laptop
        { fps: 10, qrbox: { width: 240, height: 240 } },
        (text) => {
          if (doneRef.current) return; // the callback can come several times
          doneRef.current = true;
          stop();
          onScan(text);
        },
        () => {} // "no QR code in this frame", called all the time
      );
      setRunning(true);
    } catch (e) {
      scannerRef.current = null;
      onError(`The camera could not be started (${e?.message || e}). Use "Upload image" or "Paste text" instead.`);
    }
  }

  // switch the camera off when the user leaves the tab or the page
  useEffect(() => () => void stop(), []);

  return (
    <div>
      <div id="qr-camera" className="camera-box" />
      {running ? (
        <button className="secondary" onClick={stop}>
          Stop camera
        </button>
      ) : (
        <button className="primary" onClick={start}>
          Start camera
        </button>
      )}
      <p className="muted">Hold the QR code from the other window or phone in front of the camera.</p>
    </div>
  );
}

function ImageScanner({ onScan, onError, busy }) {
  async function read(event) {
    const file = event.target.files?.[0];
    event.target.value = ""; // the same file can be picked again
    if (!file) return;
    onError(null);
    const scanner = new Html5Qrcode("qr-file");
    try {
      onScan(await scanner.scanFile(file, false));
    } catch {
      onError("No QR code was found in this image. Try a sharper screenshot, or paste the text.");
    } finally {
      scanner.clear();
    }
  }

  return (
    <div>
      <div id="qr-file" hidden />
      <label className="upload-box">
        <input type="file" accept="image/*" onChange={read} disabled={busy} />
        <b>Choose an image of the QR code</b>
        <span className="muted">A screenshot or a photo (PNG or JPG)</span>
      </label>
    </div>
  );
}

function PasteCode({ onScan, busy }) {
  const [text, setText] = useState("");
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        if (text.trim()) onScan(text);
      }}
    >
      <textarea
        rows={3}
        value={text}
        onChange={(e) => setText(e.target.value)}
        placeholder="FNQR|1|QR-...|WAL-...|12.50|EUR|...|..."
        aria-label="QR code text"
      />
      <p className="muted">The receiver's page has a "Copy the code as text" link under the QR code.</p>
      <button className="primary" type="submit" disabled={busy || !text.trim()}>
        Check code
      </button>
    </form>
  );
}

function PaymentResult({ payment, walletId, onAgain }) {
  const ok = payment.status === "COMPLETED";
  return (
    <div className={`card result ${ok ? "ok" : "rejected"}`}>
      <div className="result-icon">{ok ? "✓" : "✕"}</div>
      <h2>{ok ? "Paid" : "Payment rejected"}</h2>
      <p>
        {formatMoney(payment.amount)} to <b>{payment.to.name}</b>
      </p>
      {!ok && (
        <p className="message error">
          {REJECTION_TEXT[payment.rejectionReason] || payment.rejectionReason} No money was sent. The QR code is
          still valid, you can try again.
        </p>
      )}
      <p className="muted">
        {payment.note} · {payment.paymentId}
      </p>
      <div className="button-row">
        <button className="secondary" onClick={onAgain}>
          Scan another code
        </button>
        <Link className="button primary" to={walletPath("/dashboard", walletId)}>
          Back to the dashboard
        </Link>
      </div>
    </div>
  );
}
