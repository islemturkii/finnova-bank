// Deploy FinNovaBank to the local Ganache chain (or any RPC) and save its
// address to public/deployment.json, where the DApp reads it.
//
//   npm run deploy               deploy if there is no contract yet on this chain
//   npm run deploy -- --force    always deploy a new contract
//
// Environment variables:
//   RPC_URL       default http://127.0.0.1:8545 (Ganache)
//   DEPLOYER_KEY  private key of the deployer. Not needed for Ganache, whose
//                 accounts are unlocked: account (0), Customer A, deploys.

import { readFile, writeFile, mkdir } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import path from "node:path";
import { ethers } from "ethers";
import { compile, ARTIFACT } from "./compile.mjs";

const HERE = path.dirname(fileURLToPath(import.meta.url));
export const DEPLOYMENTS = path.join(HERE, "..", "public", "deployment.json");

async function readJson(file) {
  try {
    return JSON.parse(await readFile(file, "utf8"));
  } catch {
    return null;
  }
}

export async function deploy({ rpcUrl = "http://127.0.0.1:8545", force = false, out = DEPLOYMENTS, deployerKey } = {}) {
  const provider = new ethers.JsonRpcProvider(rpcUrl, undefined, { staticNetwork: true, cacheTimeout: -1 });
  let network;
  try {
    network = await provider.getNetwork();
  } catch {
    provider.destroy();
    throw new Error(`No blockchain at ${rpcUrl}. Start Ganache first: npm run chain`);
  }
  const chainId = Number(network.chainId);
  const deployments = (await readJson(out)) ?? {};
  const previous = deployments[chainId];

  // a contract from an earlier run is still there (Ganache keeps its database)
  if (previous && !force && (await provider.getCode(previous.address)) !== "0x") {
    provider.destroy();
    return { ...previous, reused: true };
  }

  const artifact = (await readJson(ARTIFACT)) ?? (await compile());
  const signer = deployerKey ? new ethers.Wallet(deployerKey, provider) : await provider.getSigner(0);
  const factory = new ethers.ContractFactory(artifact.abi, artifact.bytecode, signer);
  const contract = await factory.deploy();
  const receipt = await contract.deploymentTransaction().wait();

  const record = {
    network: chainId === 1337 ? "Ganache Local" : network.name,
    chainId,
    address: await contract.getAddress(),
    deployer: await signer.getAddress(),
    txHash: receipt.hash,
    blockNumber: receipt.blockNumber,
    compiler: artifact.compiler,
    deployedAt: new Date().toISOString(),
  };
  deployments[chainId] = record;
  await mkdir(path.dirname(out), { recursive: true });
  await writeFile(out, JSON.stringify(deployments, null, 2) + "\n");
  provider.destroy();
  return record;
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  try {
    const r = await deploy({
      rpcUrl: process.env.RPC_URL,
      force: process.argv.includes("--force"),
      deployerKey: process.env.DEPLOYER_KEY,
    });
    console.log(r.reused ? "FinNovaBank is already deployed on this chain:" : "FinNovaBank deployed:");
    console.log(`  network   ${r.network} (chain ID ${r.chainId})`);
    console.log(`  address   ${r.address}`);
    console.log(`  deployer  ${r.deployer}`);
    console.log(`  tx        ${r.txHash} (block ${r.blockNumber})`);
    console.log(`Saved to ${path.relative(process.cwd(), DEPLOYMENTS)}. Start the DApp with: npm run dev`);
  } catch (e) {
    console.error(e.message);
    process.exit(1);
  }
}
