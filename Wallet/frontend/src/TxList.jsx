// The list of wallet transactions, used by the History page and the dashboard
import { formatDateTime, formatMoney } from "./api.js";

export const TX_TYPES = {
  TOPUP: { label: "Top-up", icon: "+" },
  P2P_OUT: { label: "Sent", icon: "↑" },
  P2P_IN: { label: "Received", icon: "↓" },
  QR_PAY: { label: "QR payment", icon: "▣" },
  QR_RECEIVE: { label: "QR received", icon: "▣" },
  CHAIN_OUT: { label: "To blockchain", icon: "Ξ" },
  CHAIN_IN: { label: "From blockchain", icon: "Ξ" },
};

const STATUS_TEXT = { FAILED: "Card declined", REJECTED: "Rejected" };
// a failed blockchain move is not a card problem: the ETH could not be sent
const CHAIN_STATUS_TEXT = { FAILED: "Not sent", REJECTED: "Rejected" };

export default function TxList({ items, empty = "No payments yet." }) {
  if (items.length === 0) return <p className="muted empty">{empty}</p>;
  return (
    <ul className="tx-list">
      {items.map((tx) => (
        <TxRow key={tx.txId} tx={tx} />
      ))}
    </ul>
  );
}

function TxRow({ tx }) {
  const type = TX_TYPES[tx.type] ?? { label: tx.type, icon: "•" };
  const done = tx.status === "COMPLETED";
  const sign = tx.direction === "CREDIT" ? "+" : "−";
  return (
    <li className={`tx ${done ? "" : "not-done"}`}>
      <span className={`tx-icon ${tx.direction.toLowerCase()}`} aria-hidden="true">
        {type.icon}
      </span>
      <span className="tx-main">
        <b>{tx.counterparty}</b>
        <span className="muted">
          {type.label} · {tx.reference}
        </span>
        <span className="muted">{formatDateTime(tx.createdAt)}</span>
      </span>
      <span className="tx-side">
        <span className={`tx-amount ${done ? tx.direction.toLowerCase() : ""}`}>
          {sign}
          {formatMoney(tx.amount)}
        </span>
        {!done && <span className={`tx-status ${tx.status.toLowerCase()}`}>{(tx.type.startsWith("CHAIN") ? CHAIN_STATUS_TEXT : STATUS_TEXT)[tx.status] ?? tx.status}</span>}
      </span>
    </li>
  );
}
