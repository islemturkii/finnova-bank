// Small helper for calling our Flask API.
// There is no real login (see PLAN.md section 8), so the app uses the fixed
// demo token, the same as in Swagger.

import { useCallback, useEffect, useState } from "react";

const API_BASE = "/api/v1";
const API_TOKEN = "finnova-demo-token";

// The demo users from API/database.py
export const DEMO_USERS = [
  {
    name: "Alex Demo",
    customerId: "CUS-DEMO0001",
    walletId: "WAL-DEMO0001",
    email: "alex.demo@finnova.example",
    phone: "+36300000000",
  },
  {
    name: "Maya Kovacs",
    customerId: "CUS-DEMO0002",
    walletId: "WAL-DEMO0002",
    email: "maya.kovacs@finnova.example",
    phone: "+36301234567",
  },
];

// Every error from the API has the same format: status, error, message, timestamp.
// We keep the code (for example QR_EXPIRED) so a page can react to it.
export class ApiError extends Error {
  constructor(status, code, message) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

export async function api(method, path, body, extraHeaders = {}) {
  const options = {
    method,
    headers: { Authorization: `Bearer ${API_TOKEN}`, ...extraHeaders },
  };
  if (body !== undefined) {
    options.headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(body);
  }
  let response;
  try {
    response = await fetch(API_BASE + path, options);
  } catch {
    throw new ApiError(0, "NETWORK_ERROR", "The FinNova server cannot be reached. Is python app.py running?");
  }
  let data = null;
  try {
    data = await response.json();
  } catch {
    // not JSON, for example a proxy error page
  }
  if (!response.ok) {
    throw new ApiError(
      response.status,
      data?.error || "ERROR",
      data?.message || `Request failed (${response.status})`
    );
  }
  return data;
}

// A new key for every new payment. The same key is sent again if the user
// clicks twice or the request is retried, so the money only moves once.
export function newIdempotencyKey() {
  if (window.crypto?.randomUUID) return window.crypto.randomUUID();
  return `key-${Date.now()}-${Math.random().toString(16).slice(2)}`;
}

export function formatMoney(money) {
  const amount = Number(money.amount).toLocaleString("en-US", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
  return `${amount} ${money.currency}`;
}

// "10", "10.5", "10,50" -> "10.00", "10.50", "10.50" (the API wants 2 decimals).
// Returns null if the text is not a valid amount above 0.
export function parseAmount(text) {
  const clean = String(text).trim().replace(",", ".");
  if (!/^\d{1,12}(\.\d{1,2})?$/.test(clean)) return null;
  const [whole, fraction = ""] = clean.split(".");
  const amount = `${Number(whole)}.${fraction.padEnd(2, "0")}`;
  return Number(amount) > 0 ? amount : null;
}

export function formatDateTime(iso) {
  return new Date(iso).toLocaleString("en-GB", {
    day: "2-digit",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function initials(name) {
  return name
    .split(" ")
    .map((part) => part[0])
    .join("");
}

// The rejection reasons of the risk check, in words for the customer
export const REJECTION_TEXT = {
  INSUFFICIENT_FUNDS: "There is not enough money in your wallet.",
  DAILY_LIMIT_EXCEEDED: "This payment is over your daily limit.",
  FRAUD_SUSPECTED: "Too many payments in a short time. Please wait a few minutes and try again.",
};

// Every page after the user picker has the wallet in the URL (?wallet=...),
// so two browser windows can show two different users.
export function walletPath(path, walletId, extra = {}) {
  const params = new URLSearchParams({ wallet: walletId, ...extra });
  return `${path}?${params}`;
}

// Load the wallet and give a function to load it again
export function useWallet(walletId) {
  const [wallet, setWallet] = useState(null);
  const [error, setError] = useState(null);

  const reload = useCallback(async () => {
    if (!walletId) return null;
    try {
      const data = await api("GET", `/wallets/${encodeURIComponent(walletId)}`);
      setWallet(data);
      setError(null);
      return data;
    } catch (e) {
      setError(e.message);
      return null;
    }
  }, [walletId]);

  useEffect(() => {
    reload();
  }, [reload]);

  return { wallet, error, reload };
}
