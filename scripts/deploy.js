const hre = require("hardhat");
const fs = require("fs");
const path = require("path");

async function main() {
  const [deployer] = await hre.ethers.getSigners();
  console.log("Deploying with account:", deployer.address);

  const CTIToken = await hre.ethers.getContractFactory("CTIToken");
  const token = await CTIToken.deploy(deployer.address);
  await token.waitForDeployment();
  console.log("CTIToken:", await token.getAddress());

  const CTIRegistry = await hre.ethers.getContractFactory("CTIRegistry");
  const registry = await CTIRegistry.deploy(deployer.address);
  await registry.waitForDeployment();
  console.log("CTIRegistry:", await registry.getAddress());

  const CTIThreatIntel = await hre.ethers.getContractFactory("CTIThreatIntel");
  const threatIntel = await CTIThreatIntel.deploy(await registry.getAddress());
  await threatIntel.waitForDeployment();
  console.log("CTIThreatIntel:", await threatIntel.getAddress());

  const CTIValidation = await hre.ethers.getContractFactory("CTIValidation");
  const validation = await CTIValidation.deploy(
    await registry.getAddress(),
    await threatIntel.getAddress(),
    await token.getAddress()
  );
  await validation.waitForDeployment();
  console.log("CTIValidation:", await validation.getAddress());

  // Wire permissions
  await (await threatIntel.setValidationContract(await validation.getAddress())).wait();
  await (await token.setMinter(await validation.getAddress())).wait();
  console.log("Wired CTIThreatIntel -> CTIValidation and CTIToken minter -> CTIValidation");

  // Write deployment info + ABIs for the Flask backend to consume
  const artifactsDir = path.join(__dirname, "..", "backend", "chain_artifacts");
  fs.mkdirSync(artifactsDir, { recursive: true });

  const contracts = { CTIToken: token, CTIRegistry: registry, CTIThreatIntel: threatIntel, CTIValidation: validation };
  const deployment = { network: hre.network.name, deployer: deployer.address, contracts: {} };

  for (const [name, instance] of Object.entries(contracts)) {
    const artifact = await hre.artifacts.readArtifact(name);
    fs.writeFileSync(
      path.join(artifactsDir, `${name}.json`),
      JSON.stringify({ abi: artifact.abi }, null, 2)
    );
    deployment.contracts[name] = await instance.getAddress();
  }

  fs.writeFileSync(
    path.join(artifactsDir, "deployment.json"),
    JSON.stringify(deployment, null, 2)
  );
  console.log("\nWrote ABIs + addresses to backend/chain_artifacts/");
}

main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
