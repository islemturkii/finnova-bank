// Everything the DApp needs from the blockchain, without React, so the tests
// can use the same code (test/bank.test.mjs).

import { ethers } from "ethers";
import artifact from "./contract/FinNovaBank.json" with { type: "json" };

export const ABI = artifact.abi;

// The local Ganache chain started by `npm run chain`
export const LOCAL_CHAIN = {
  chainId: 1337,
  hexId: "0x539",
  name: "Ganache Local",
  rpcUrl: "http://127.0.0.1:8545",
};

// Ganache --wallet.deterministic always creates the same accounts.
// Accounts (0) and (1) are the two customers of the demo.
export const KNOWN_ACCOUNTS = {
  "0x90f8bf6a479f320ead074411a4b0e7944ea8c9c1": "Customer A",
  "0xffcf8fdee72ac11b5c542428b35eef5769c409f0": "Customer B",
  "0x22d491bde2303f2f43325b2108d26f1eaba1e32b": "Customer C",
  // account (9): the FinNova Wallet app moves money in and out of the contract with it
  "0x1df62f291b2e969fb0849d99d9ce41e2f137006e": "FinNova Wallet",
};

export function accountName(address) {
  return address ? KNOWN_ACCOUNTS[address.toLowerCase()] ?? null : null;
}

export function shortAddress(address) {
  return address ? `${address.slice(0, 6)}…${address.slice(-4)}` : "";
}

/** 5000000000000000000n → "5", 1234567800000000000000n → "1,234.5678" (max 4 decimals) */
export function formatEth(wei, decimals = 4) {
  const [whole, fraction = ""] = ethers.formatEther(wei).split(".");
  const cut = fraction.slice(0, decimals).replace(/0+$/, "");
  const grouped = whole.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  return cut ? `${grouped}.${cut}` : grouped;
}

/** Parse what the user typed ("1.5", "0,25") into wei. Throws a readable error. */
export function parseAmount(text) {
  const clean = String(text).trim().replace(",", ".");
  if (!/^\d+(\.\d+)?$/.test(clean)) throw new Error("Enter an amount in ETH, for example 1.5");
  let wei;
  try {
    wei = ethers.parseEther(clean);
  } catch {
    throw new Error("Use at most 18 decimals");
  }
  if (wei <= 0n) throw new Error("The amount must be more than 0");
  return wei;
}

/** The message to show for a failed transaction or call. */
export function errorMessage(error) {
  if (!error) return "Unknown error";
  if (error.code === "ACTION_REJECTED" || error.code === 4001 || error.info?.error?.code === 4001) {
    return "You rejected the request in MetaMask.";
  }
  if (error.code === 4100 || error.error?.code === 4100 || error.info?.error?.code === 4100) {
    return "MetaMask has not allowed this site to use your account on this network. Click Disconnect, then connect again.";
  }
  if (error.reason) return `The contract refused: ${error.reason}`;
  const nested = error.info?.error?.message ?? error.error?.message;
  const message = nested ?? error.shortMessage ?? error.message ?? String(error);
  const revert = /revert(?:ed)?:?\s*(.+)$/i.exec(message);
  if (revert) return `The contract refused: ${revert[1]}`;
  return message;
}

export function bankContract(address, runner) {
  return new ethers.Contract(address, ABI, runner);
}

/**
 * Balances for the account: bank balance, ETH in the wallet, bank totals.
 * checkBalance() returns the balance of msg.sender, so the call is made
 * "from" the account (a VoidSigner sets the from field without signing).
 */
export async function loadBalances(address, provider, account) {
  const contract = bankContract(address, new ethers.VoidSigner(account, provider));
  const [bank, wallet, totalDeposits, contractBalance] = await Promise.all([
    contract.checkBalance(),
    provider.getBalance(account),
    contract.totalDeposits(),
    contract.contractBalance(),
  ]);
  return { bank, wallet, totalDeposits, contractBalance };
}

/**
 * Completed transactions of an account, newest first, read from the events
 * the contract emits. Only successful transactions emit events, so a
 * reverted transaction never shows up here.
 */
export async function loadHistory(contract, provider, account, fromBlock = 0) {
  const f = contract.filters;
  const [deposits, withdrawals, sent, received] = await Promise.all([
    contract.queryFilter(f.Deposited(account), fromBlock),
    contract.queryFilter(f.Withdrawn(account), fromBlock),
    contract.queryFilter(f.Transferred(account, null), fromBlock),
    contract.queryFilter(f.Transferred(null, account), fromBlock),
  ]);

  const rows = [
    ...deposits.map((e) => ({ type: "Deposit", amount: e.args.amount, counterparty: null, balanceAfter: e.args.newBalance, event: e })),
    ...withdrawals.map((e) => ({ type: "Withdrawal", amount: e.args.amount, counterparty: null, balanceAfter: e.args.newBalance, event: e })),
    ...sent.map((e) => ({ type: "Transfer out", amount: e.args.amount, counterparty: e.args.to, event: e })),
    ...received.map((e) => ({ type: "Transfer in", amount: e.args.amount, counterparty: e.args.from, event: e })),
  ];

  // time of each block (one request per block)
  const blocks = [...new Set(rows.map((r) => r.event.blockNumber))];
  const times = new Map(
    await Promise.all(blocks.map(async (n) => [n, (await provider.getBlock(n))?.timestamp ?? null])),
  );

  return rows
    .map(({ event, ...row }) => ({
      ...row,
      id: `${event.transactionHash}-${event.index}`,
      txHash: event.transactionHash,
      blockNumber: event.blockNumber,
      logIndex: event.index,
      timestamp: times.get(event.blockNumber),
    }))
    .sort((a, b) => b.blockNumber - a.blockNumber || b.logIndex - a.logIndex);
}
