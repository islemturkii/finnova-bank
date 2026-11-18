// Tests for the DApp's blockchain code (src/bank.js) against a real Ganache
// chain started inside the test, so nothing has to run beforehand:
//   npm test

import { test, before, after } from "node:test";
import assert from "node:assert/strict";
import { mkdtemp } from "node:fs/promises";
import { tmpdir } from "node:os";
import path from "node:path";
import ganache from "ganache";
import { ethers } from "ethers";
import { deploy } from "../scripts/deploy.mjs";
import {
  accountName,
  bankContract,
  errorMessage,
  formatEth,
  loadBalances,
  loadHistory,
  parseAmount,
} from "../src/bank.js";

const PORT = 8599;
const RPC = `http://127.0.0.1:${PORT}`;
const eth = (n) => ethers.parseEther(String(n));

let server, provider, address, deployment, deploymentsFile, A, B;

before(async () => {
  server = ganache.server({
    wallet: { deterministic: true },
    chain: { chainId: 1337 },
    logging: { quiet: true },
  });
  await server.listen(PORT);
  deploymentsFile = path.join(await mkdtemp(path.join(tmpdir(), "finnova-")), "deployment.json");
  deployment = await deploy({ rpcUrl: RPC, out: deploymentsFile });
  address = deployment.address;
  provider = new ethers.JsonRpcProvider(RPC, 1337, { staticNetwork: true, cacheTimeout: -1 });
  A = await provider.getSigner(0);
  B = await provider.getSigner(1);
});

after(async () => {
  provider.destroy();
  await server.close();
});

const bankAs = (signer) => bankContract(address, signer);

test("formatEth shows at most 4 decimals and groups thousands", () => {
  assert.equal(formatEth(eth(5)), "5");
  assert.equal(formatEth(eth("1.5")), "1.5");
  assert.equal(formatEth(eth("1234.56789")), "1,234.5678");
  assert.equal(formatEth(0n), "0");
});

test("parseAmount accepts ETH amounts and rejects bad input", () => {
  assert.equal(parseAmount("1.5"), eth("1.5"));
  assert.equal(parseAmount("0,25"), eth("0.25"));
  assert.throws(() => parseAmount(""), /Enter an amount/);
  assert.throws(() => parseAmount("abc"), /Enter an amount/);
  assert.throws(() => parseAmount("-1"), /Enter an amount/);
  assert.throws(() => parseAmount("0"), /more than 0/);
});

test("the Ganache demo accounts have names", () => {
  assert.equal(accountName("0x90F8bf6A479f320ead074411a4B0e7944Ea8c9C1"), "Customer A");
  assert.equal(accountName("0xffcf8fdee72ac11b5c542428b35eef5769c409f0"), "Customer B");
  assert.equal(accountName("0x0000000000000000000000000000000000000001"), null);
});

test("deploy writes the contract on the chain and reuses it the second time", async () => {
  assert.equal(deployment.chainId, 1337);
  assert.notEqual(await provider.getCode(address), "0x");
  const again = await deploy({ rpcUrl: RPC, out: deploymentsFile });
  assert.equal(again.reused, true);
  assert.equal(again.address, address);
  const forced = await deploy({ rpcUrl: RPC, out: path.join(path.dirname(deploymentsFile), "other.json"), force: true });
  assert.notEqual(forced.address, address, "--force deploys a new contract");
});

test("a new account has a balance of 0 and no history", async () => {
  const b = await loadBalances(address, provider, await A.getAddress());
  assert.equal(b.bank, 0n);
  assert.deepEqual(await loadHistory(bankAs(provider), provider, await A.getAddress()), []);
});

test("deposit, withdraw, transfer: balances and history follow", async () => {
  const a = await A.getAddress();
  const b = await B.getAddress();
  const walletBefore = await provider.getBalance(a);

  await (await bankAs(A).deposit({ value: eth(5) })).wait();
  let bal = await loadBalances(address, provider, a);
  assert.equal(bal.bank, eth(5), "checkBalance after deposit");
  assert.ok(bal.wallet < walletBefore - eth(5) + eth("0.01"), "the ETH left the wallet");

  await (await bankAs(A).withdraw(eth(1))).wait();
  await (await bankAs(A).transfer(b, eth("1.5"))).wait();

  bal = await loadBalances(address, provider, a);
  assert.equal(bal.bank, eth("2.5"));
  assert.equal((await loadBalances(address, provider, b)).bank, eth("1.5"));
  assert.equal(bal.totalDeposits, eth(4));
  assert.equal(bal.contractBalance, eth(4));

  const history = await loadHistory(bankAs(provider), provider, a, deployment.blockNumber);
  assert.deepEqual(
    history.map((r) => [r.type, r.amount]),
    [
      ["Transfer out", eth("1.5")],
      ["Withdrawal", eth(1)],
      ["Deposit", eth(5)],
    ],
  );
  assert.equal(history[0].counterparty, b);
  assert.equal(history[2].balanceAfter, eth(5));
  assert.ok(history.every((r) => r.timestamp > 0 && r.txHash.startsWith("0x")));

  const historyB = await loadHistory(bankAs(provider), provider, b);
  assert.deepEqual(historyB.map((r) => [r.type, r.amount, r.counterparty]), [["Transfer in", eth("1.5"), a]]);
});

test("a refused transaction gives the contract's reason and changes nothing", async () => {
  const b = await B.getAddress();
  await assert.rejects(
    async () => (await bankAs(B).withdraw(eth(10))).wait(),
    (e) => {
      assert.equal(errorMessage(e), "The contract refused: Insufficient balance");
      return true;
    },
  );
  await assert.rejects(
    async () => (await bankAs(B).transfer(b, eth(1))).wait(),
    (e) => errorMessage(e) === "The contract refused: Cannot transfer to yourself",
  );
  assert.equal((await loadBalances(address, provider, b)).bank, eth("1.5"));
  assert.equal((await loadHistory(bankAs(provider), provider, b)).length, 1, "only completed transactions are listed");
});

test("a user who rejects in MetaMask gets a clear message", () => {
  assert.equal(errorMessage({ code: "ACTION_REJECTED" }), "You rejected the request in MetaMask.");
  assert.equal(errorMessage({ code: 4001, message: "User denied" }), "You rejected the request in MetaMask.");
});
