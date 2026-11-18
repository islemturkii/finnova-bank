import { accountName, shortAddress } from "./bank.js";

/** A round avatar whose colour comes from the address, so accounts are easy to tell apart. */
export function Avatar({ address, size = 32 }) {
  const hue = parseInt(address.slice(2, 8), 16) % 360;
  const name = accountName(address);
  const letters = name ? name.replace("Customer ", "") : address.slice(2, 4).toUpperCase();
  return (
    <span
      className="avatar"
      style={{ width: size, height: size, fontSize: size * 0.42, background: `hsl(${hue} 45% 42%)` }}
      aria-hidden="true"
    >
      {letters}
    </span>
  );
}

/** "Customer B 0xFFcf…09f0", or only the short address for unknown accounts. */
export function AddressLabel({ address }) {
  const name = accountName(address);
  return (
    <span className="address-label" title={address}>
      {name && <b>{name}</b>} <code>{shortAddress(address)}</code>
    </span>
  );
}

export function formatTime(seconds) {
  if (seconds == null) return "";
  return new Date(seconds * 1000).toLocaleString("en-GB", {
    day: "2-digit",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
}
