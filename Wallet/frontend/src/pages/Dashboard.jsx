import { useEffect, useState } from "react";
import { Link, Navigate, useSearchParams } from "react-router";
import { api, formatDateTime, formatMoney, initials, walletPath } from "../api.js";
import TxList from "../TxList.jsx";

const REFRESH_MS = 5000;

const ACTIONS = [
  { label: "Top up", path: "/topup", hint: "by card" },
  { label: "Send", path: "/send", hint: "to a FinNova wallet" },
  { label: "Receive with QR", path: "/receive", hint: "show a QR code" },
  { label: "Pay with QR", path: "/pay", hint: "scan a QR code" },
  { label: "History", path: "/history", hint: "all payments" },
  { label: "Blockchain", path: "/blockchain", hint: "move money to and from the DApp" },
  { label: "Ask FinNova", path: "/assistant", hint: "questions about fees and limits" },
];

export default function Dashboard() {
  const [params] = useSearchParams();
  const walletId = params.get("wallet");
  const topupId = params.get("topup");   // set when we come back from the card checkout

  const [wallet, setWallet] = useState(null);
  const [topup, setTopup] = useState(null);
  const [recent, setRecent] = useState(null);
  const [customer, setCustomer] = useState(null);
  const [error, setError] = useState(null);
  const [updatedAt, setUpdatedAt] = useState(null);

  useEffect(() => {
    if (!walletId) return undefined;

    async function load() {
      try {
        setWallet(await api("GET", `/wallets/${encodeURIComponent(walletId)}`));
        const history = await api("GET", `/wallets/${encodeURIComponent(walletId)}/transactions?size=5`);
        setRecent(history.items);
        if (topupId) {
          setTopup(await api("GET", `/wallets/${encodeURIComponent(walletId)}/topups/${encodeURIComponent(topupId)}`));
        }
        setError(null);
        setUpdatedAt(new Date());
      } catch (e) {
        setError(e.message);
      }
    }

    load();
    // check again every 5 seconds, so a top-up or an incoming transfer shows up
    const timer = setInterval(load, REFRESH_MS);
    return () => clearInterval(timer);
  }, [walletId, topupId]);

  // the owner's details do not change during the demo, so they are loaded once
  const customerId = wallet?.customerId;
  useEffect(() => {
    if (!customerId) return;
    api("GET", `/customers/${encodeURIComponent(customerId)}`)
      .then(setCustomer)
      .catch((e) => setError(e.message));
  }, [customerId]);

  if (!walletId) return <Navigate to="/" replace />;

  return (
    <>
      <h1>{wallet ? `Hello, ${wallet.ownerName.split(" ")[0]}` : "Wallet"}</h1>

      {error && <div className="message error">{error}</div>}
      {topup && <TopupMessage topup={topup} />}

      {wallet && (
        <div className="card balance-card">
          <div className="muted">Balance</div>
          <div className="balance">{formatMoney(wallet.balance)}</div>
          <div className="facts">
            <span>
              Daily limit: <b>{formatMoney(wallet.dailyLimit)}</b>
            </span>
            <span>
              Wallet: <b>{wallet.walletId}</b>
            </span>
            <span className="status-badge">{wallet.status}</span>
          </div>
        </div>
      )}

      <div className="card">
        <div className="actions">
          {ACTIONS.map(({ label, path, hint }) => (
            <Link key={label} className="action" to={walletPath(path, walletId)}>
              {label}
              <small>{hint}</small>
            </Link>
          ))}
        </div>
      </div>

      {customer && wallet && <OwnerDetails customer={customer} wallet={wallet} />}

      {recent && (
        <div className="card">
          <div className="card-title">
            <h2>Recent payments</h2>
            <Link to={walletPath("/history", walletId)}>See all</Link>
          </div>
          <TxList items={recent} />
        </div>
      )}

      {updatedAt && <p className="muted">Updated {updatedAt.toLocaleTimeString()}</p>}
    </>
  );
}

function OwnerDetails({ customer, wallet }) {
  const { personalDetails: person, contactInfo: contact, address, identityDocument: document } = customer;
  const name = `${person.firstName} ${person.lastName}`;
  return (
    <div className="card">
      <div className="owner">
        <span className="avatar">{initials(name)}</span>
        <span>
          <b>{name}</b>
          <br />
          <span className="muted">Customer {customer.customerId}</span>
        </span>
        <span className="status-badge">{customer.status}</span>
      </div>
      <dl className="details">
        <dt>E-mail</dt>
        <dd>{contact.email}</dd>
        <dt>Phone</dt>
        <dd>{contact.phoneNumber}</dd>
        <dt>Address</dt>
        <dd>
          {address.street}, {address.postalCode} {address.city}, {address.country}
        </dd>
        <dt>Date of birth</dt>
        <dd>{person.dateOfBirth}</dd>
        <dt>Nationality</dt>
        <dd>{person.nationality}</dd>
        <dt>ID document</dt>
        <dd>
          {document.documentType === "ID_CARD" ? "ID card" : "Passport"} {document.documentNumber}, valid until{" "}
          {document.expiryDate}
        </dd>
        <dt>Customer since</dt>
        <dd>{formatDateTime(customer.registeredAt)}</dd>
        <dt>Wallet opened</dt>
        <dd>{formatDateTime(wallet.createdAt)}</dd>
      </dl>
      <p className="muted">
        Other users can send you money with your e-mail, your phone number or your wallet ID {wallet.walletId}.
      </p>
    </div>
  );
}

function TopupMessage({ topup }) {
  const amount = formatMoney(topup.amount);
  if (topup.status === "SUCCEEDED") {
    return <div className="message ok">Top-up of {amount} succeeded.</div>;
  }
  if (topup.status === "FAILED") {
    return <div className="message error">Top-up of {amount} was cancelled. Your balance did not change.</div>;
  }
  if (topup.failureReason) {
    return (
      <div className="message error">
        Top-up of {amount} is not paid: the card was declined ({topup.failureReason}).
      </div>
    );
  }
  // with Stripe the webhook can arrive a moment after the customer comes back
  return <div className="message info">Waiting for the card payment of {amount}...</div>;
}
