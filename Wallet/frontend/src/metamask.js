// MetaMask for the Blockchain page: connect, sign the link message, switch to the
// Ganache network and send transfer(operator, amount) in the FinNova Bank contract.
// The same contract as the Lab 11 DApp in Blockchain/dapp.

import { BrowserProvider, Contract, formatEther, parseEther } from "ethers";

const BANK_ABI = [
  "function transfer(address to, uint256 amount)",
  "function balanceOf(address account) view returns (uint256)",
];

export function hasMetaMask() {
  return typeof window !== "undefined" && Boolean(window.ethereum);
}

const errorCodes = (e) => [e?.code, e?.error?.code, e?.info?.error?.code, e?.data?.originalError?.code];

export function metamaskError(e) {
  const codes = errorCodes(e);
  if (codes.includes(4001) || codes.includes("ACTION_REJECTED")) return "You rejected the request in MetaMask.";
  if (codes.includes(-32002)) return "MetaMask is already asking you. Open MetaMask to answer.";
  if (codes.includes(4100)) return "MetaMask has not allowed this site to use the account. Try again and allow it.";
  const message = e?.info?.error?.message ?? e?.shortMessage ?? e?.message ?? String(e);
  const revert = /revert(?:ed)?:?\s*(.+)$/i.exec(message);
  return revert ? `The contract refused: ${revert[1]}` : message;
}

export function shortHex(value) {
  return value ? `${value.slice(0, 6)}…${value.slice(-4)}` : "";
}

export function sameAddress(a, b) {
  return Boolean(a && b) && a.toLowerCase() === b.toLowerCase();
}

/** Ask MetaMask for the account (opens MetaMask the first time). */
export async function connectAccount() {
  const accounts = await window.ethereum.request({ method: "eth_requestAccounts" });
  if (!accounts?.length) throw new Error("MetaMask did not give an account.");
  return accounts[0];
}

/** personal_sign: MetaMask shows the text, the user signs it. No gas, no transaction. */
export async function signMessage(address, message) {
  return window.ethereum.request({ method: "personal_sign", params: [message, address] });
}

/** Make sure MetaMask is on the chain of the contract (adds Ganache if MetaMask does not know it). */
export async function switchToChain(chainId, name, rpcUrl) {
  const hexId = `0x${chainId.toString(16)}`;
  const current = await window.ethereum.request({ method: "eth_chainId" });
  if (Number(current) === chainId) return;
  try {
    await window.ethereum.request({ method: "wallet_switchEthereumChain", params: [{ chainId: hexId }] });
  } catch (e) {
    if (!errorCodes(e).includes(4902)) throw e;
    await window.ethereum.request({
      method: "wallet_addEthereumChain",
      params: [{ chainId: hexId, chainName: name, rpcUrls: [rpcUrl],
                 nativeCurrency: { name: "Ether", symbol: "ETH", decimals: 18 } }],
    });
  }
}

/**
 * The customer's transfer(operator, wei) in the contract. onSent is called with
 * the hash as soon as MetaMask sent it, then we wait for the block.
 */
export async function sendToOperator({ config, from, wei, onSent }) {
  await switchToChain(config.chainId, config.network, config.rpcUrl);
  const provider = new BrowserProvider(window.ethereum, config.chainId);
  const send = async () => {
    const bank = new Contract(config.contract, BANK_ABI, await provider.getSigner(from));
    return bank.transfer(config.operator, wei);
  };
  let tx;
  try {
    tx = await send();
  } catch (e) {
    if (!errorCodes(e).includes(4100)) throw e;
    // the site has no permission for this account or network yet: ask, then try again
    await window.ethereum.request({ method: "wallet_requestPermissions", params: [{ eth_accounts: {} }] });
    tx = await send();
  }
  onSent?.(tx.hash);
  const receipt = await tx.wait();
  if (receipt.status !== 1) throw new Error("The transaction failed on the chain.");
  return receipt.hash;
}

/** "0.01" -> wei (bigint), or null if it is not an amount above 0 */
export function parseEth(text) {
  const clean = String(text).trim().replace(",", ".");
  if (!/^\d+(\.\d{1,18})?$/.test(clean)) return null;
  const wei = parseEther(clean);
  return wei > 0n ? wei : null;
}

/** wei -> "0.0125" (at most 6 decimals) */
export function formatEth(wei) {
  const [whole, fraction = ""] = formatEther(wei).split(".");
  const cut = fraction.slice(0, 6).replace(/0+$/, "");
  return cut ? `${whole}.${cut}` : whole;
}

const rateCents = (rate) => BigInt(Math.round(Number(rate.perEth) * 100));

/** What the API pays for this many wei: rounded down to the cent, the same as the server */
export function weiToEur(wei, rate) {
  const cents = (wei * rateCents(rate)) / 10n ** 18n;
  return (Number(cents) / 100).toFixed(2);
}

/** "20.00" EUR -> wei at the rate, rounded down, the same as the server */
export function eurToWei(amount, rate) {
  const cents = BigInt(Math.round(Number(amount) * 100));
  return (cents * 10n ** 18n) / rateCents(rate);
}
