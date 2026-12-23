// Creates (or reuses) 4 demo org wallets, funds them from the deployer if
// needed, registers them in CTIRegistry, and indexes them in the backend.
//
//   npm run demo:sepolia:setup
const { WALLET_FILE, setupDemo } = require("./lib/sepolia-demo");

async function main() {
  await setupDemo();
  console.log(`\nDemo wallets: ${WALLET_FILE}`);
  console.log("Import a wallet's private key into MetaMask to use the web UI as that org.");
}

main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
