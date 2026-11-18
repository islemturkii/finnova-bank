import { useEffect, useState } from "react";
import { useWallet } from "./useWallet.js";
import { LOCAL_CHAIN, accountName, shortAddress } from "./bank.js";
import Dashboard from "./Dashboard.jsx";
import { Avatar } from "./components.jsx";

// public/deployment.json is written by `npm run deploy`: { "<chainId>": { address, ... } }
function useDeployments() {
  const [deployments, setDeployments] = useState(undefined);
  useEffect(() => {
    fetch(`${import.meta.env.BASE_URL}deployment.json`, { cache: "no-store" })
      .then((r) => (r.ok ? r.json() : {}))
      .catch(() => ({}))
      .then(setDeployments);
  }, []);
  return deployments;
}

export default function App() {
  const wallet = useWallet();
  const deployments = useDeployments();
  const onLocalChain = wallet.chainId === LOCAL_CHAIN.chainId;
  const deployment = deployments?.[wallet.chainId];

  return (
    <>
      <header className="topbar">
        <div className="brand">
          <span className="logo">FinNova Bank</span>
          <span className="tag">DApp</span>
        </div>
        {wallet.account && (
          <div className="topbar-right">
            <span className={`pill ${onLocalChain ? "ok" : "warn"}`}>
              <span className="dot" />
              {onLocalChain ? `${LOCAL_CHAIN.name} · ${LOCAL_CHAIN.chainId}` : `Chain ${wallet.chainId}`}
            </span>
            <span className="pill account" title={wallet.account}>
              <Avatar address={wallet.account} size={22} />
              {accountName(wallet.account) && <b>{accountName(wallet.account)}</b>}
              <code>{shortAddress(wallet.account)}</code>
            </span>
            <button className="link-button" onClick={wallet.disconnect}>
              Disconnect
            </button>
          </div>
        )}
      </header>

      <main>
        <Screen wallet={wallet} deployments={deployments} deployment={deployment} onLocalChain={onLocalChain} />
      </main>
    </>
  );
}

function Screen({ wallet, deployments, deployment, onLocalChain }) {
  if (!wallet.checked || deployments === undefined) return <p className="muted">Loading…</p>;

  if (!wallet.hasMetaMask) {
    return (
      <Intro title="MetaMask is not installed">
        <p>
          This DApp talks to the FinNova Bank smart contract through MetaMask. Install the MetaMask extension
          from <a href="https://metamask.io/download/" target="_blank" rel="noreferrer">metamask.io</a> in
          this browser, then reload the page.
        </p>
      </Intro>
    );
  }

  if (!wallet.account) {
    return (
      <Intro title="Banking on the blockchain">
        <p>
          Deposit ETH into your FinNova Bank account, transfer it to another blockchain address, check your
          balance and see every completed transaction. Each operation is a transaction of the FinNovaBank
          smart contract, signed by you in MetaMask.
        </p>
        <button className="primary big" onClick={wallet.connect} disabled={wallet.busy}>
          {wallet.busy ? "Waiting for MetaMask…" : "Connect MetaMask"}
        </button>
        {wallet.error && <p className="error">{wallet.error}</p>}
      </Intro>
    );
  }

  if (!onLocalChain && !deployment) {
    return (
      <Intro title="Switch to the Ganache network">
        <p>
          MetaMask is on chain {wallet.chainId}. The FinNova Bank contract runs on <b>{LOCAL_CHAIN.name}</b>{" "}
          (chain ID {LOCAL_CHAIN.chainId}, {LOCAL_CHAIN.rpcUrl}). Start it with <code>npm run chain</code>.
        </p>
        <button className="primary big" onClick={wallet.switchNetwork} disabled={wallet.busy}>
          {wallet.busy ? "Waiting for MetaMask…" : `Switch to ${LOCAL_CHAIN.name}`}
        </button>
        {wallet.error && <p className="error">{wallet.error}</p>}
      </Intro>
    );
  }

  return (
    <Dashboard
      key={`${wallet.chainId}-${wallet.account}`}
      provider={wallet.provider}
      account={wallet.account}
      chainId={wallet.chainId}
      deployment={deployment}
    />
  );
}

function Intro({ title, children }) {
  return (
    <section className="intro card">
      <div className="intro-mark" aria-hidden="true">
        <svg viewBox="0 0 48 48" width="48" height="48">
          <path d="M24 4 42 14v20L24 44 6 34V14z" fill="none" stroke="currentColor" strokeWidth="3" strokeLinejoin="round" />
          <path d="M24 4v40M6 14l36 20M42 14 6 34" stroke="currentColor" strokeWidth="1.5" opacity=".35" />
        </svg>
      </div>
      <h1>{title}</h1>
      {children}
    </section>
  );
}
