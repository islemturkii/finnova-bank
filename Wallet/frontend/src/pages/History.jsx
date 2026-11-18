import { useEffect, useState } from "react";
import { useSearchParams } from "react-router";
import { api, useWallet } from "../api.js";
import { PageHeader, RequireWallet } from "../components.jsx";
import TxList, { TX_TYPES } from "../TxList.jsx";

const PAGE_SIZE = 10;

const TYPE_FILTERS = [{ value: "", label: "All" }].concat(
  Object.entries(TX_TYPES).map(([value, { label }]) => ({ value, label }))
);

// Payment history with filters by type, status and date, and pages.
// The filters are in the URL, so a reload (or a screenshot) shows the same list.
export default function History() {
  const [params, setParams] = useSearchParams();
  const walletId = params.get("wallet");
  const filters = {
    type: params.get("type") || "",
    status: params.get("status") || "",
    from: params.get("from") || "",
    to: params.get("to") || "",
  };
  const page = Math.max(1, Number(params.get("page")) || 1);
  const { wallet } = useWallet(walletId);

  const [result, setResult] = useState(null);
  const [error, setError] = useState(null);

  const query = new URLSearchParams({ page, size: PAGE_SIZE });
  for (const [key, value] of Object.entries(filters)) if (value) query.set(key, value);
  const queryText = query.toString();

  useEffect(() => {
    if (!walletId) return undefined;
    let stopped = false;
    api("GET", `/wallets/${encodeURIComponent(walletId)}/transactions?${queryText}`)
      .then((data) => {
        if (!stopped) {
          setResult(data);
          setError(null);
        }
      })
      .catch((e) => !stopped && setError(e.message));
    return () => {
      stopped = true;
    };
  }, [walletId, queryText]);

  // Start from the URL in the address bar, not from params: after a quick second
  // click React may not have rendered the first change yet, and params would
  // still have the old filters.
  function updateUrl(change) {
    const next = new URLSearchParams(window.location.search);
    change(next);
    setParams(next);
  }

  // change one filter and go back to page 1
  function setFilter(key, value) {
    updateUrl((next) => {
      if (value) next.set(key, value);
      else next.delete(key);
      next.delete("page");
    });
  }

  function goToPage(number) {
    updateUrl((next) => next.set("page", number));
  }

  function clearFilters() {
    setParams({ wallet: walletId });
  }

  const anyFilter = Object.values(filters).some(Boolean);

  return (
    <RequireWallet walletId={walletId}>
      <PageHeader title="Payment history" walletId={walletId} wallet={wallet} />
      {error && <div className="message error">{error}</div>}

      <div className="card filters">
        <div className="chips" role="group" aria-label="Type">
          {TYPE_FILTERS.map(({ value, label }) => (
            <button
              key={label}
              type="button"
              className={`chip ${filters.type === value ? "active" : ""}`}
              aria-pressed={filters.type === value}
              onClick={() => setFilter("type", value)}
            >
              {label}
            </button>
          ))}
        </div>
        <div className="filter-row">
          <label>
            <span className="muted">Status</span>
            <select value={filters.status} onChange={(e) => setFilter("status", e.target.value)}>
              <option value="">All</option>
              <option value="COMPLETED">Completed</option>
              <option value="REJECTED">Rejected</option>
              <option value="FAILED">Card declined</option>
            </select>
          </label>
          <label>
            <span className="muted">From</span>
            <input type="date" value={filters.from} onChange={(e) => setFilter("from", e.target.value)} />
          </label>
          <label>
            <span className="muted">To</span>
            <input type="date" value={filters.to} onChange={(e) => setFilter("to", e.target.value)} />
          </label>
        </div>
        {anyFilter && (
          <button type="button" className="link-button" onClick={clearFilters}>
            Clear filters
          </button>
        )}
      </div>

      {result && (
        <div className="card">
          <div className="muted list-count">
            {result.totalItems} {result.totalItems === 1 ? "payment" : "payments"}
            {anyFilter ? " match the filters" : ""}
          </div>
          <TxList items={result.items} empty={anyFilter ? "No payments match the filters." : "No payments yet."} />
          {result.totalPages > 1 && (
            <div className="pager">
              <button className="secondary" disabled={page <= 1} onClick={() => goToPage(page - 1)}>
                ← Newer
              </button>
              <span className="muted">
                Page {result.page} of {result.totalPages}
              </span>
              <button
                className="secondary"
                disabled={page >= result.totalPages}
                onClick={() => goToPage(page + 1)}
              >
                Older →
              </button>
            </div>
          )}
        </div>
      )}
    </RequireWallet>
  );
}
