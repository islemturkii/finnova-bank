import { useNavigate } from "react-router";
import { DEMO_USERS, initials } from "../api.js";

export default function PickUser() {
  const navigate = useNavigate();

  return (
    <>
      <h1>Pick a demo user</h1>
      <p className="muted">
        There is no real login in the demo. Open a second browser window and pick the other
        user to see money leave one wallet and arrive in the other.
      </p>
      <div className="user-list">
        {DEMO_USERS.map((user) => (
          // the wallet is in the URL, so two windows can show two different users
          <button
            key={user.walletId}
            className="user-button"
            onClick={() => navigate(`/dashboard?wallet=${encodeURIComponent(user.walletId)}`)}
          >
            <span className="avatar">{initials(user.name)}</span>
            <span>
              <b>{user.name}</b>
              <br />
              <span className="muted">Wallet {user.walletId}</span>
            </span>
          </button>
        ))}
      </div>
    </>
  );
}
