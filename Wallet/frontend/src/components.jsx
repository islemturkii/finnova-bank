// Small building blocks that several pages use
import { Link, Navigate, useSearchParams } from "react-router";
import { DEMO_USERS, formatMoney, walletPath } from "./api.js";

// Title of a page with a link back to the dashboard and the balance on the right
export function PageHeader({ title, walletId, wallet }) {
  return (
    <div className="page-header">
      <Link to={walletPath("/dashboard", walletId)} className="back">
        ← Dashboard
      </Link>
      <h1>{title}</h1>
      {wallet && <div className="muted">Balance {formatMoney(wallet.balance)}</div>}
    </div>
  );
}

// Every page needs ?wallet=..., without it we go back to the user picker
export function useWalletParam() {
  const [params] = useSearchParams();
  return params.get("wallet");
}

export function RequireWallet({ walletId, children }) {
  if (!walletId) return <Navigate to="/" replace />;
  return children;
}

export function AmountInput({ value, onChange, currency, autoFocus, quickAmounts = [] }) {
  return (
    <>
      <div className="amount-input">
        <input
          type="text"
          inputMode="decimal"
          placeholder="0.00"
          value={value}
          autoFocus={autoFocus}
          onChange={(e) => onChange(e.target.value)}
          aria-label="Amount"
        />
        <span>{currency}</span>
      </div>
      {quickAmounts.length > 0 && (
        <div className="chips">
          {quickAmounts.map((amount) => (
            <button type="button" key={amount} className="chip" onClick={() => onChange(amount)}>
              {amount} {currency}
            </button>
          ))}
        </div>
      )}
    </>
  );
}

// For the demo: one click fills in the other demo user
export function OtherDemoUsers({ walletId, onPick }) {
  const others = DEMO_USERS.filter((user) => user.walletId !== walletId);
  return (
    <div className="chips">
      {others.flatMap((user) =>
        [user.email, user.phone, user.walletId].map((value) => (
          <button type="button" key={value} className="chip" onClick={() => onPick(value)}>
            {user.name.split(" ")[0]}: {value}
          </button>
        ))
      )}
    </div>
  );
}

export function Field({ label, children, hint }) {
  return (
    <label className="field">
      <span className="field-label">{label}</span>
      {children}
      {hint && <span className="muted">{hint}</span>}
    </label>
  );
}
