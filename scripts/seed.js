// Seeds a local dev deployment with demo organizations:
//   1. registers them on-chain through CTIRegistry (signed by the owner/deployer)
//   2. indexes them in the Flask backend via POST /api/orgs (which verifies
//      the registration transaction receipt on-chain)
//
// Intended for the local Hardhat node where several funded signers exist:
//   npx hardhat node            # terminal 1
//   npm run deploy:local        # terminal 2
//   npm run seed:local          # terminal 3 (backend running on :5000)
//
// For Sepolia (single deployer key), pass org definitions explicitly:
//   SEED_ORGS='[{"address":"0x...","name":"Acme Bank","sector":"Banking","role":"ANALYST"}]' npm run seed:local
const hre = require("hardhat");
const fs = require("fs");
const path = require("path");

const ROLE = { ANALYST: 1, VALIDATOR: 2, ADMIN: 3 };
const API_BASE = process.env.API_BASE || "http://127.0.0.1:5000";

async function main() {
  const network = hre.network.name;
  const deploymentPath = path.join(__dirname, "..", "backend", "chain_artifacts", "deployment.json");
  if (!fs.existsSync(deploymentPath)) {
    throw new Error("No deployment found. Run `npm run deploy:local` first.");
  }
  const deployment = JSON.parse(fs.readFileSync(deploymentPath, "utf8"));
  if (deployment.network !== network) {
    throw new Error(
      `deployment.json is for network "${deployment.network}" but this script ran on "${network}". ` +
      `Deploy to ${network} first (or run with --network ${deployment.network}).`
    );
  }

  const signers = await hre.ethers.getSigners();
  const [owner] = signers;

  let orgs;
  if (process.env.SEED_ORGS) {
    orgs = JSON.parse(process.env.SEED_ORGS);
  } else {
    const demo = [
      { name: "Acme Bank", sector: "Banking", role: "ANALYST" },
      { name: "MedSecure Health", sector: "Healthcare", role: "VALIDATOR" },
      { name: "GridWatch Energy", sector: "Energy", role: "VALIDATOR" },
    ];
    orgs = signers.slice(1, 1 + demo.length).map((s, i) => ({ ...demo[i], address: s.address }));
    if (orgs.length === 0) {
      throw new Error(
        "No extra funded signers on this network. The default demo seed is for a local Hardhat node; " +
        "otherwise provide SEED_ORGS as a JSON array of {address,name,sector,role}."
      );
    }
  }

  const registry = await hre.ethers.getContractAt(
    "CTIRegistry", deployment.contracts.CTIRegistry, owner
  );

  for (const org of orgs) {
    const roleName = (org.role || "ANALYST").toUpperCase();
    const role = ROLE[roleName];
    if (!role) throw new Error(`Unknown role "${org.role}" for ${org.name}`);

    const existing = await registry.organizations(org.address);
    if (existing.joinedAt !== 0n) {
      console.log(`${org.name} (${org.address}) is already registered on-chain — skipping.`);
      continue;
    }

    const tx = await registry.registerOrganization(org.address, org.name, org.sector, role);
    const receipt = await tx.wait();
    console.log(`Registered ${org.name} [${org.sector}/${roleName}] on-chain: ${receipt.hash}`);

    try {
      const res = await fetch(`${API_BASE}/api/orgs`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ wallet_address: org.address, tx_hash: receipt.hash }),
      });
      const data = await res.json();
      if (!res.ok) {
        console.warn(`  backend indexing skipped: ${data.error || res.status}`);
      } else {
        console.log(`  indexed in backend (org id ${data.id})`);
      }
    } catch (err) {
      console.warn(`  backend not reachable at ${API_BASE} (${err.message}); org stays unindexed.`);
    }
  }
}

main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
