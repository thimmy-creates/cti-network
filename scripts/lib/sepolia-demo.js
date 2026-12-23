// Shared helpers for the Sepolia demo scripts:
//   - scripts/sepolia-setup.js  (create/fund/register/index demo orgs)
//   - scripts/sepolia-e2e.js    (drive the full submit -> vote -> reward -> decrypt/erase flow)
//
// Demo org private keys are written to scripts/.sepolia-demo-wallets.json
// (gitignored). They are throwaway Sepolia testnet wallets - never reuse
// them on mainnet or put real funds in them.
const fs = require("fs");
const path = require("path");

const WALLET_FILE = path.join(__dirname, "..", ".sepolia-demo-wallets.json");
const API_BASE = process.env.API_BASE || "http://127.0.0.1:5000";
const ROLES = { ANALYST: 1, VALIDATOR: 2, ADMIN: 3 };
const FUND_ETH = "0.004";
const MIN_BALANCE_ETH = "0.0015";

const DEMO_ORGS = [
  { id: "submitter", name: "Acme Bank", sector: "Banking", role: "ANALYST" },
  { id: "validatorA", name: "MedSecure Health", sector: "Healthcare", role: "VALIDATOR" },
  { id: "validatorB", name: "GridWatch Energy", sector: "Energy", role: "VALIDATOR" },
  { id: "validatorC", name: "RetailCo", sector: "Retail", role: "VALIDATOR" },
];

function hre() {
  return require("hardhat");
}

async function apiRequest(method, pathname, body, expected = [200, 201]) {
  const expectedList = Array.isArray(expected) ? expected : [expected];
  let res;
  try {
    res = await fetch(`${API_BASE}${pathname}`, {
      method,
      headers: body !== undefined ? { "Content-Type": "application/json" } : undefined,
      body: body !== undefined ? JSON.stringify(body) : undefined,
    });
  } catch (err) {
    throw new Error(
      `Backend unreachable at ${API_BASE} (${err.message}). Start it with "python app.py" in backend/.`
    );
  }
  let data = null;
  try {
    data = await res.json();
  } catch {
    /* non-JSON response */
  }
  if (!expectedList.includes(res.status)) {
    const detail = data && (data.error || JSON.stringify(data));
    throw new Error(
      `${method} ${pathname} expected HTTP ${expectedList.join("/")} but got ${res.status}: ${detail}`
    );
  }
  return { status: res.status, data };
}

function loadWalletData() {
  if (!fs.existsSync(WALLET_FILE)) return null;
  return JSON.parse(fs.readFileSync(WALLET_FILE, "utf8"));
}

function saveWalletData(data) {
  fs.mkdirSync(path.dirname(WALLET_FILE), { recursive: true });
  fs.writeFileSync(WALLET_FILE, JSON.stringify(data, null, 2), { encoding: "utf8", mode: 0o600 });
}

function createWalletData(network) {
  const { ethers } = hre();
  const orgs = {};
  for (const def of DEMO_ORGS) {
    const wallet = ethers.Wallet.createRandom();
    orgs[def.id] = {
      ...def,
      address: wallet.address,
      privateKey: wallet.privateKey,
    };
  }
  return { network, createdAt: new Date().toISOString(), orgs };
}

async function loadContracts(owner) {
  const { ethers, network } = hre();
  const deploymentPath = path.join(__dirname, "..", "..", "backend", "chain_artifacts", "deployment.json");
  if (!fs.existsSync(deploymentPath)) {
    throw new Error("Missing backend/chain_artifacts/deployment.json - deploy the contracts first.");
  }
  const deployment = JSON.parse(fs.readFileSync(deploymentPath, "utf8"));
  if (deployment.network !== network.name) {
    throw new Error(
      `deployment.json is for "${deployment.network}" but Hardhat is running on "${network.name}". ` +
        `Deploy to ${network.name} or pass --network ${deployment.network}.`
    );
  }
  const get = (name) => ethers.getContractAt(name, deployment.contracts[name], owner);
  return {
    deployment,
    registry: await get("CTIRegistry"),
    intel: await get("CTIThreatIntel"),
    validation: await get("CTIValidation"),
    token: await get("CTIToken"),
  };
}

function walletFor(data, orgId) {
  const { ethers } = hre();
  const org = data.orgs[orgId];
  if (!org) throw new Error(`No demo wallet for "${orgId}" in ${WALLET_FILE}`);
  return { org, wallet: new ethers.Wallet(org.privateKey, ethers.provider) };
}

async function signAction(wallet, action, submissionId) {
  const message = `CTI Network: ${action} submission #${submissionId}`;
  const signature = await wallet.signMessage(message);
  return { address: wallet.address, signature };
}

async function setupDemo() {
  const { ethers } = hre();
  const [owner] = await ethers.getSigners();
  const contracts = await loadContracts(owner);
  console.log(`Network: ${hre().network.name} | owner: ${owner.address}`);

  let data = loadWalletData();
  if (!data) {
    data = createWalletData(hre().network.name);
    saveWalletData(data);
    console.log(
      `Generated ${DEMO_ORGS.length} demo org wallets -> ${path.relative(process.cwd(), WALLET_FILE)} (gitignored)`
    );
  } else if (data.network !== hre().network.name) {
    throw new Error(
      `Wallet file is for network "${data.network}" but we are on "${hre().network.name}". ` +
        "Delete it to generate fresh wallets for this network."
    );
  }

  const indexed = new Set(
    (await apiRequest("GET", "/api/orgs", undefined, 200)).data.map((o) =>
      o.wallet_address.toLowerCase()
    )
  );

  for (const def of DEMO_ORGS) {
    const org = data.orgs[def.id];
    if (!org) {
      throw new Error(`Wallet file is missing "${def.id}". Delete ${WALLET_FILE} to regenerate.`);
    }
    const address = org.address;

    const balance = await ethers.provider.getBalance(address);
    if (balance < ethers.parseEther(MIN_BALANCE_ETH)) {
      const tx = await owner.sendTransaction({ to: address, value: ethers.parseEther(FUND_ETH) });
      await tx.wait();
      console.log(`  funded ${org.name} (${address}) with ${FUND_ETH} ETH: ${tx.hash}`);
    } else {
      console.log(`  ${org.name} (${address}) already funded (${ethers.formatEther(balance)} ETH)`);
    }

    const onchain = await contracts.registry.organizations(address);
    if (onchain.joinedAt === 0n) {
      const tx = await contracts.registry.registerOrganization(
        address,
        org.name,
        org.sector,
        ROLES[org.role]
      );
      const receipt = await tx.wait();
      org.registrationTxHash = receipt.hash;
      saveWalletData(data);
      console.log(`  registered ${org.name} [${org.sector}/${org.role}] on-chain: ${receipt.hash}`);
    } else {
      console.log(`  ${org.name} already registered on-chain`);
    }

    if (!indexed.has(address.toLowerCase())) {
      if (!org.registrationTxHash) {
        throw new Error(
          `${org.name} is registered on-chain but has no stored registration tx hash. ` +
            "Index it manually via POST /api/orgs."
        );
      }
      const res = await apiRequest(
        "POST",
        "/api/orgs",
        { wallet_address: address, tx_hash: org.registrationTxHash },
        201
      );
      console.log(`  indexed ${org.name} in backend (org id ${res.data.id})`);
    } else {
      console.log(`  ${org.name} already indexed in backend`);
    }
  }

  return { data, contracts, owner };
}

module.exports = {
  API_BASE,
  DEMO_ORGS,
  ROLES,
  WALLET_FILE,
  apiRequest,
  loadContracts,
  loadWalletData,
  saveWalletData,
  setupDemo,
  signAction,
  walletFor,
};
