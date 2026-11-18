import { Suspense, lazy } from "react";
import { Link, Navigate, Route, Routes } from "react-router";
import PickUser from "./pages/PickUser.jsx";
import Dashboard from "./pages/Dashboard.jsx";
import TopUp from "./pages/TopUp.jsx";
import Send from "./pages/Send.jsx";
import Receive from "./pages/Receive.jsx";
import History from "./pages/History.jsx";
import Assistant from "./pages/Assistant.jsx";

// the QR scanner library is big, so it is only loaded when the page is opened
const PayQr = lazy(() => import("./pages/PayQr.jsx"));
// the same for ethers.js (MetaMask), only needed on the Blockchain page
const Blockchain = lazy(() => import("./pages/Blockchain.jsx"));

export default function App() {
  return (
    <>
      <header className="topbar">
        <Link to="/" className="logo">FinNova Wallet</Link>
        <nav className="topnav">
          <Link to="/assistant">Ask FinNova</Link>
          <a href="/docs">API docs</a>
        </nav>
      </header>
      <main>
        <Suspense fallback={<p className="muted">Loading...</p>}>
          <Routes>
            <Route path="/" element={<PickUser />} />
            <Route path="/dashboard" element={<Dashboard />} />
            <Route path="/topup" element={<TopUp />} />
            <Route path="/send" element={<Send />} />
            <Route path="/receive" element={<Receive />} />
            <Route path="/pay" element={<PayQr />} />
            <Route path="/history" element={<History />} />
            <Route path="/blockchain" element={<Blockchain />} />
            <Route path="/assistant" element={<Assistant />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </Suspense>
      </main>
    </>
  );
}
