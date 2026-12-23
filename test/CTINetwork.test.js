const { expect } = require("chai");
const { ethers } = require("hardhat");

const ANALYST = 1;
const VALIDATOR = 2;

async function deployFixture() {
  const [deployer, submitter, voterA, voterB, voterC, outsider] = await ethers.getSigners();

  const Token = await ethers.getContractFactory("CTIToken");
  const token = await Token.deploy(deployer.address);
  await token.waitForDeployment();

  const Registry = await ethers.getContractFactory("CTIRegistry");
  const registry = await Registry.deploy(deployer.address);
  await registry.waitForDeployment();

  const ThreatIntel = await ethers.getContractFactory("CTIThreatIntel");
  const intel = await ThreatIntel.deploy(await registry.getAddress());
  await intel.waitForDeployment();

  const Validation = await ethers.getContractFactory("CTIValidation");
  const validation = await Validation.deploy(
    await registry.getAddress(),
    await intel.getAddress(),
    await token.getAddress()
  );
  await validation.waitForDeployment();

  await intel.setValidationContract(await validation.getAddress());
  await token.setMinter(await validation.getAddress());

  await registry.registerOrganization(submitter.address, "Acme Bank", "Banking", ANALYST);
  await registry.registerOrganization(voterA.address, "MedSecure Health", "Healthcare", VALIDATOR);
  await registry.registerOrganization(voterB.address, "GridWatch Energy", "Energy", VALIDATOR);
  await registry.registerOrganization(voterC.address, "RetailCo", "Retail", VALIDATOR);

  return { deployer, submitter, voterA, voterB, voterC, outsider, token, registry, intel, validation };
}

const CID = "QmExampleCid123";
const CONTENT_HASH = ethers.keccak256(ethers.toUtf8Bytes("stix-bundle-bytes"));

describe("CTI Network", function () {
  let ctx;

  beforeEach(async function () {
    ctx = await deployFixture();
  });

  describe("Deployment wiring", function () {
    it("sets CTIValidation as the threat-intel writer and token minter", async function () {
      expect(await ctx.intel.validationContract()).to.equal(await ctx.validation.getAddress());
      expect(await ctx.token.minter()).to.equal(await ctx.validation.getAddress());
    });

    it("prevents re-wiring the validation contract", async function () {
      await expect(
        ctx.intel.setValidationContract(ctx.deployer.address)
      ).to.be.revertedWith("CTIThreatIntel: already set");
    });
  });

  describe("CTIRegistry", function () {
    it("registers organizations with role/sector and reports active membership", async function () {
      const org = await ctx.registry.organizations(ctx.submitter.address);
      expect(org.name).to.equal("Acme Bank");
      expect(org.sector).to.equal("Banking");
      expect(org.role).to.equal(ANALYST);
      expect(org.active).to.equal(true);
      expect(await ctx.registry.isActiveMember(ctx.submitter.address)).to.equal(true);
      expect(await ctx.registry.isActiveMember(ctx.outsider.address)).to.equal(false);
      expect(await ctx.registry.totalOrganizations()).to.equal(4);
    });

    it("only lets the owner register or deactivate organizations", async function () {
      await expect(
        ctx.registry.connect(ctx.outsider).registerOrganization(ctx.outsider.address, "Rogue", "Other", ANALYST)
      ).to.be.revertedWithCustomError(ctx.registry, "OwnableUnauthorizedAccount");

      await expect(
        ctx.registry.registerOrganization(ctx.submitter.address, "Dup", "Other", ANALYST)
      ).to.be.revertedWith("CTIRegistry: already registered");

      await expect(
        ctx.registry.registerOrganization(ctx.outsider.address, "NoRole", "Other", 0)
      ).to.be.revertedWith("CTIRegistry: invalid role");

      await expect(ctx.registry.setActive(ctx.submitter.address, false))
        .to.emit(ctx.registry, "OrganizationStatusChanged")
        .withArgs(ctx.submitter.address, false);
      expect(await ctx.registry.isActiveMember(ctx.submitter.address)).to.equal(false);

      await expect(ctx.registry.setActive(ctx.outsider.address, false))
        .to.be.revertedWith("CTIRegistry: not registered");
    });
  });

  describe("CTIThreatIntel", function () {
    it("lets an active member submit and stores CID + hash + type", async function () {
      await expect(ctx.intel.connect(ctx.submitter).submitThreat(CID, CONTENT_HASH, "indicator"))
        .to.emit(ctx.intel, "ThreatSubmitted")
        .withArgs(0, ctx.submitter.address, CID, CONTENT_HASH, "indicator");

      const sub = await ctx.intel.getSubmission(0);
      expect(sub.submitter).to.equal(ctx.submitter.address);
      expect(sub.ipfsCid).to.equal(CID);
      expect(sub.contentHash).to.equal(CONTENT_HASH);
      expect(sub.stixType).to.equal("indicator");
      expect(sub.status).to.equal(0); // PENDING
      expect(await ctx.intel.totalSubmissions()).to.equal(1);
    });

    it("rejects submissions from non-members and empty CIDs", async function () {
      await expect(
        ctx.intel.connect(ctx.outsider).submitThreat(CID, CONTENT_HASH, "indicator")
      ).to.be.revertedWith("CTIThreatIntel: not a registered org");

      await expect(
        ctx.intel.connect(ctx.submitter).submitThreat("", CONTENT_HASH, "indicator")
      ).to.be.revertedWith("CTIThreatIntel: empty CID");
    });

    it("only lets the validation contract update status", async function () {
      await ctx.intel.connect(ctx.submitter).submitThreat(CID, CONTENT_HASH, "indicator");
      await expect(ctx.intel.connect(ctx.outsider).updateStatus(0, 1))
        .to.be.revertedWith("CTIThreatIntel: caller is not validation contract");
    });
  });

  describe("CTIValidation", function () {
    beforeEach(async function () {
      await ctx.intel.connect(ctx.submitter).submitThreat(CID, CONTENT_HASH, "indicator");
    });

    it("validates at quorum with >=60% approval and mints the 10 CTIT reward", async function () {
      await ctx.validation.connect(ctx.voterA).castVote(0, true);
      await ctx.validation.connect(ctx.voterB).castVote(0, true);

      // Two votes is not yet a quorum.
      expect(await ctx.validation.finalized(0)).to.equal(false);
      expect((await ctx.intel.getSubmission(0)).status).to.equal(0);

      await expect(ctx.validation.connect(ctx.voterC).castVote(0, false))
        .to.emit(ctx.validation, "Finalized")
        .withArgs(0, true, 2, 1);

      expect(await ctx.validation.finalized(0)).to.equal(true);
      expect(await ctx.validation.approveCount(0)).to.equal(2);
      expect(await ctx.validation.rejectCount(0)).to.equal(1);
      expect((await ctx.intel.getSubmission(0)).status).to.equal(1); // VALIDATED
      expect(await ctx.token.balanceOf(ctx.submitter.address)).to.equal(ethers.parseEther("10"));
    });

    it("rejects when approval falls below 60% and mints nothing", async function () {
      await ctx.validation.connect(ctx.voterA).castVote(0, true);
      await ctx.validation.connect(ctx.voterB).castVote(0, false);
      await expect(ctx.validation.connect(ctx.voterC).castVote(0, false))
        .to.emit(ctx.validation, "Finalized")
        .withArgs(0, false, 1, 2);

      expect((await ctx.intel.getSubmission(0)).status).to.equal(2); // REJECTED
      expect(await ctx.token.balanceOf(ctx.submitter.address)).to.equal(0);
    });

    it("blocks self-votes, double votes, non-members, and votes after finalization", async function () {
      await expect(ctx.validation.connect(ctx.submitter).castVote(0, true))
        .to.be.revertedWith("CTIValidation: cannot vote on own submission");

      await expect(ctx.validation.connect(ctx.outsider).castVote(0, true))
        .to.be.revertedWith("CTIValidation: not a registered org");

      await ctx.validation.connect(ctx.voterA).castVote(0, true);
      await expect(ctx.validation.connect(ctx.voterA).castVote(0, true))
        .to.be.revertedWith("CTIValidation: already voted");

      await ctx.validation.connect(ctx.voterB).castVote(0, true);
      await ctx.validation.connect(ctx.voterC).castVote(0, true);
      await expect(ctx.validation.connect(ctx.voterC).castVote(0, false))
        .to.be.revertedWith("CTIValidation: already finalized");
    });
  });

  describe("CTIToken", function () {
    it("restricts minting to the configured minter", async function () {
      await expect(ctx.token.connect(ctx.outsider).mint(ctx.outsider.address, 1))
        .to.be.revertedWith("CTIToken: caller is not the minter");
    });
  });
});
