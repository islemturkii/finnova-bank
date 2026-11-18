// Compile ../contracts/FinNovaBank.sol with solc-js and save the ABI and the
// bytecode to src/contract/FinNovaBank.json. The DApp imports the ABI from
// there and scripts/deploy.mjs deploys the bytecode.
//
// Same settings as in Remix: solc 0.8.26, EVM version paris (Ganache does not
// support the newest opcodes), optimizer off.

import { readFile, writeFile, mkdir } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import path from "node:path";
import solc from "solc";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const SOURCE = path.join(HERE, "..", "..", "contracts", "FinNovaBank.sol");
export const ARTIFACT = path.join(HERE, "..", "src", "contract", "FinNovaBank.json");

export async function compile() {
  const input = {
    language: "Solidity",
    sources: { "FinNovaBank.sol": { content: await readFile(SOURCE, "utf8") } },
    settings: {
      evmVersion: "paris",
      optimizer: { enabled: false },
      outputSelection: { "*": { "*": ["abi", "evm.bytecode.object"] } },
    },
  };
  const output = JSON.parse(solc.compile(JSON.stringify(input)));
  const errors = (output.errors ?? []).filter((e) => e.severity === "error");
  if (errors.length) {
    throw new Error(errors.map((e) => e.formattedMessage).join("\n"));
  }
  const contract = output.contracts["FinNovaBank.sol"].FinNovaBank;
  const artifact = {
    contractName: "FinNovaBank",
    compiler: `solc ${solc.version()}`,
    evmVersion: "paris",
    abi: contract.abi,
    bytecode: "0x" + contract.evm.bytecode.object,
  };
  await mkdir(path.dirname(ARTIFACT), { recursive: true });
  await writeFile(ARTIFACT, JSON.stringify(artifact, null, 2) + "\n");
  return artifact;
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const artifact = await compile();
  console.log(`Compiled FinNovaBank with ${artifact.compiler} (EVM ${artifact.evmVersion})`);
  console.log(`ABI and bytecode saved to ${path.relative(process.cwd(), ARTIFACT)}`);
}
