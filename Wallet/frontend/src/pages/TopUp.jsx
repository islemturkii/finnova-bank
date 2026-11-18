import { useState } from "react";
import { api, parseAmount, useWallet } from "../api.js";
import { AmountInput, Field, PageHeader, RequireWallet, useWalletParam } from "../components.jsx";

// Top up by card: amount -> checkout page of the gateway (Stripe or mock) -> back to the dashboard.
// The wallet is only credited when the gateway's webhook says the card was charged.
export default function TopUp() {
  const walletId = useWalletParam();
  const { wallet, error: loadError } = useWallet(walletId);
  const [amount, setAmount] = useState("");
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);

  async function start(event) {
    event.preventDefault();
    const value = parseAmount(amount);
    if (!value) {
      setError("Enter an amount above 0, for example 20 or 12.50.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const topup = await api("POST", `/wallets/${encodeURIComponent(walletId)}/topups`, {
        amount: { amount: value, currency: wallet.balance.currency },
      });
      // off to the card form. The gateway sends the customer back to the dashboard.
      window.location.assign(topup.checkoutUrl);
    } catch (e) {
      setError(e.message);
      setBusy(false);
    }
  }

  return (
    <RequireWallet walletId={walletId}>
      <PageHeader title="Top up" walletId={walletId} wallet={wallet} />
      {(error || loadError) && <div className="message error">{error || loadError}</div>}

      {wallet && (
        <form className="card" onSubmit={start}>
          <Field label="Amount" hint="At most 1000.00 per top-up">
            <AmountInput
              value={amount}
              onChange={setAmount}
              currency={wallet.balance.currency}
              autoFocus
              quickAmounts={["10", "20", "50", "100"]}
            />
          </Field>
          <button className="primary" type="submit" disabled={busy}>
            {busy ? "Opening the checkout..." : "Continue to card payment"}
          </button>
        </form>
      )}

      <div className="card muted">
        <b>Test cards</b> (no real money is used)
        <table className="test-cards">
          <tbody>
            <tr>
              <td>4242 4242 4242 4242</td>
              <td>Payment succeeds</td>
            </tr>
            <tr>
              <td>4000 0000 0000 0002</td>
              <td>Card declined</td>
            </tr>
            <tr>
              <td>4000 0000 0000 9995</td>
              <td>Insufficient funds on the card</td>
            </tr>
          </tbody>
        </table>
        Any expiry date in the future (for example 12/30) and any 3 digit CVC.
      </div>
    </RequireWallet>
  );
}
