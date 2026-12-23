// Full end-to-end smoke test against the live Sepolia deployment + running
// Flask backend. Runs setup (wallets/funding/registration/indexing) first, so
// it is safe to re-run.
//
//   npm run demo:sepolia
//
// It signs with the generated demo wallets directly (no MetaMask needed) and
// exercises: prepare -> IPFS pin -> on-chain submit -> receipt-verified index
// -> IPFS integrity verify -> public decrypt -> 3-vote quorum (approve/reject)
// -> 10 CTIT reward -> reputation + leaderboard -> attribute-gated encrypted
// submission -> wrong-sector denial -> Banking-sector decrypt -> crypto-shred
// -> post-erase 410 -> signature/action binding checks.
const { ethers } = require("hardhat");
const { apiRequest, setupDemo, signAction, walletFor } = require("./lib/sepolia-demo");

function assert(condition, message) {
  if (!condition) throw new Error(`ASSERTION FAILED: ${message}`);
  console.log(`  ok: ${message}`);
}

async function submitAndConfirm(contracts, submitter, { stixType, fields, accessAttribute }) {
  const prep = (
    await apiRequest(
      "POST",
      "/api/submissions/prepare",
      { stix_type: stixType, fields, access_attribute: accessAttribute || null },
      200
    )
  ).data;

  const contentHash = prep.content_hash.startsWith("0x")
    ? prep.content_hash
    : `0x${prep.content_hash}`;

  const tx = await contracts.intel
    .connect(submitter.wallet)
    .submitThreat(prep.ipfs_cid, contentHash, stixType);
  const receipt = await tx.wait();

  const event = receipt.logs
    .map((log) => {
      try {
        return contracts.intel.interface.parseLog(log);
      } catch {
        return null;
      }
    })
    .find((parsed) => parsed && parsed.name === "ThreatSubmitted");
  if (!event) throw new Error("ThreatSubmitted event not found in receipt");

  const onchainId = Number(event.args.id);
  const confirmed = (
    await apiRequest(
      "POST",
      "/api/submissions/confirm",
      {
        onchain_id: onchainId,
        submitter_address: submitter.org.address,
        ipfs_cid: prep.ipfs_cid,
        content_hash: contentHash,
        stix_type: stixType,
        tx_hash: receipt.hash,
        access_attribute: prep.access_attribute || null,
        key_ref: prep.key_ref || null,
      },
      201
    )
  ).data;

  const label = accessAttribute
    ? `TLP:AMBER (${accessAttribute})`
    : "TLP:CLEAR";
  console.log(
    `  case #${confirmed.onchain_id} filed [${stixType}, ${label}] | CID ${prep.ipfs_cid.slice(0, 14)}... | tx ${receipt.hash}`
  );
  return { id: confirmed.onchain_id, prep, txHash: receipt.hash };
}

async function castVotes(contracts, data, caseId, specs) {
  for (const { walletId, approve } of specs) {
    const voter = walletFor(data, walletId);
    const tx = await contracts.validation.connect(voter.wallet).castVote(caseId, approve);
    const receipt = await tx.wait();
    const res = (
      await apiRequest(
        "POST",
        "/api/validation/vote/confirm",
        {
          onchain_submission_id: caseId,
          voter_address: voter.org.address,
          approve,
          tx_hash: receipt.hash,
        },
        201
      )
    ).data;
    console.log(
      `  vote ${approve ? "APPROVE" : "REJECT"} by ${voter.org.name} | tx ${receipt.hash} | case status ${res.submission_status}`
    );
  }
}

async function main() {
  const { data, contracts } = await setupDemo();
  const submitter = walletFor(data, "submitter");
  const validatorA = walletFor(data, "validatorA");

  const startingBalance = await contracts.token.balanceOf(submitter.org.address);
  const repBefore = (
    await apiRequest("GET", `/api/reputation/${submitter.org.address}`, undefined, 200)
  ).data;

  // ------------------------------------------------------------------
  console.log("\n=== 1. Public submission (TLP:CLEAR) + quorum + reward ===");
  const pubCase = await submitAndConfirm(contracts, submitter, {
    stixType: "indicator",
    fields: {
      name: "Demo C2 IPv4 indicator",
      description: "Automated Sepolia smoke-test indicator",
      pattern: "[ipv4-addr:value = '203.0.113.10']",
    },
    accessAttribute: null,
  });

  const verified = (
    await apiRequest("GET", `/api/submissions/${pubCase.id}/verify`, undefined, 200)
  ).data;
  assert(verified.integrity_intact === true, "IPFS payload hashes to the on-chain content hash");

  const pubBundle = (
    await apiRequest("POST", `/api/submissions/${pubCase.id}/decrypt`, {}, 200)
  ).data;
  assert(
    pubBundle.stix &&
      pubBundle.stix.type === "bundle" &&
      pubBundle.stix.objects[0].type === "indicator",
    "public STIX bundle can be read back from IPFS"
  );

  await castVotes(contracts, data, pubCase.id, [
    { walletId: "validatorA", approve: true },
    { walletId: "validatorB", approve: true },
    { walletId: "validatorC", approve: false },
  ]);

  const pubValidation = (
    await apiRequest("GET", `/api/validation/${pubCase.id}`, undefined, 200)
  ).data;
  assert(pubValidation.status === "VALIDATED", "2 of 3 approvals (66% >= 60%) finalize as VALIDATED");
  assert(
    pubValidation.vote_counts.approve === 2 &&
      pubValidation.vote_counts.reject === 1 &&
      pubValidation.vote_counts.finalized === true,
    "on-chain vote counts match 2 approve / 1 reject and finalized"
  );

  const balanceAfterPub = await contracts.token.balanceOf(submitter.org.address);
  assert(
    balanceAfterPub === startingBalance + ethers.parseEther("10"),
    "submitter received the 10 CTIT reward"
  );

  const repAfterPub = (
    await apiRequest("GET", `/api/reputation/${submitter.org.address}`, undefined, 200)
  ).data;
  assert(
    repAfterPub.validated_count === repBefore.validated_count + 1,
    "reputation snapshot counted the validated submission"
  );
  assert(
    repAfterPub.wilson_score > 0,
    `Wilson score computed (${repAfterPub.wilson_score}) and token balance ${repAfterPub.token_balance}`
  );

  const board = (
    await apiRequest("GET", "/api/reputation/leaderboard", undefined, 200)
  ).data;
  assert(
    board.some((r) => r.wallet_address.toLowerCase() === submitter.org.address.toLowerCase()),
    "submitter appears on the reputation leaderboard"
  );

  // ------------------------------------------------------------------
  console.log("\n=== 2. Encrypted submission (TLP:AMBER, sector:Banking) ===");
  const encCase = await submitAndConfirm(contracts, submitter, {
    stixType: "malware",
    fields: {
      name: "Demo Loader",
      description: "Encrypted malware record for attribute-gated demo",
    },
    accessAttribute: "sector:Banking",
  });
  assert(
    encCase.prep.encrypted === true && !!encCase.prep.key_ref,
    "backend encrypted the payload and returned a key_ref"
  );

  const wrongSectorSig = await signAction(validatorA.wallet, "decrypt", encCase.id);
  const denied = await apiRequest(
    "POST",
    `/api/submissions/${encCase.id}/decrypt`,
    wrongSectorSig,
    403
  );
  assert(
    /attribute policy/i.test(denied.data.error || ""),
    `Healthcare org denied decryption of Banking-only submission (${denied.data.error})`
  );

  const bankingSig = await signAction(submitter.wallet, "decrypt", encCase.id);
  const decrypted = (
    await apiRequest("POST", `/api/submissions/${encCase.id}/decrypt`, bankingSig, 200)
  ).data;
  assert(
    decrypted.stix &&
      decrypted.stix.objects[0].type === "malware" &&
      decrypted.stix.objects[0].name === "Demo Loader",
    "Banking org unwraps the key and decrypts the STIX bundle"
  );

  await castVotes(contracts, data, encCase.id, [
    { walletId: "validatorA", approve: true },
    { walletId: "validatorB", approve: true },
    { walletId: "validatorC", approve: true },
  ]);
  const encValidation = (
    await apiRequest("GET", `/api/validation/${encCase.id}`, undefined, 200)
  ).data;
  assert(encValidation.status === "VALIDATED", "encrypted submission finalized as VALIDATED (3/3)");

  const balanceAfterEnc = await contracts.token.balanceOf(submitter.org.address);
  assert(
    balanceAfterEnc === balanceAfterPub + ethers.parseEther("10"),
    "submitter received another 10 CTIT for the encrypted submission"
  );

  // ------------------------------------------------------------------
  console.log("\n=== 3. Crypto-shredding (GDPR erase) ===");
  const shredCase = await submitAndConfirm(contracts, submitter, {
    stixType: "campaign",
    fields: {
      name: "Demo Shred Campaign",
      description: "Created to demonstrate irreversible crypto-shredding",
    },
    accessAttribute: "sector:Banking",
  });

  const unauthorizedErase = await signAction(validatorA.wallet, "erase", shredCase.id);
  const deniedErase = await apiRequest(
    "POST",
    `/api/submissions/${shredCase.id}/erase`,
    unauthorizedErase,
    403
  );
  assert(
    /only the submitting organization/i.test(deniedErase.data.error || ""),
    "non-submitter org cannot erase the key"
  );

  const wrongActionSig = await signAction(submitter.wallet, "decrypt", shredCase.id);
  const badSig = await apiRequest(
    "POST",
    `/api/submissions/${shredCase.id}/erase`,
    wrongActionSig,
    401
  );
  assert(
    /signature/i.test(badSig.data.error || ""),
    "signature is bound to the action + submission id"
  );

  const eraseSig = await signAction(submitter.wallet, "erase", shredCase.id);
  const erased = (
    await apiRequest("POST", `/api/submissions/${shredCase.id}/erase`, eraseSig, 200)
  ).data;
  assert(erased.key_erased === true, "submitter crypto-shredded the submission key");

  const postEraseSig = await signAction(submitter.wallet, "decrypt", shredCase.id);
  const gone = await apiRequest(
    "POST",
    `/api/submissions/${shredCase.id}/decrypt`,
    postEraseSig,
    410
  );
  assert(
    /erased|crypto-shredded/i.test(gone.data.error || ""),
    `decrypt after erase returns 410 Gone (${gone.data.error})`
  );

  const shredVerify = (
    await apiRequest("GET", `/api/submissions/${shredCase.id}/verify`, undefined, 200)
  ).data;
  assert(
    shredVerify.integrity_intact === true,
    "IPFS ciphertext still matches the chain after shredding (only the key is gone)"
  );

  const repeatErase = (
    await apiRequest("POST", `/api/submissions/${shredCase.id}/erase`, eraseSig, 200)
  ).data;
  assert(repeatErase.key_erased === false, "repeating erase is a harmless no-op");

  // ------------------------------------------------------------------
  console.log("\n=== Summary ===");
  const submissions = (
    await apiRequest("GET", "/api/submissions", undefined, 200)
  ).data;
  const leaderboard = (
    await apiRequest("GET", "/api/reputation/leaderboard", undefined, 200)
  ).data;
  console.log(`Indexed submissions: ${submissions.length}`);
  for (const s of submissions.slice(0, 6)) {
    console.log(
      `  #${s.onchain_id} ${s.stix_type} ${s.encrypted ? "TLP:AMBER " + s.access_attribute : "TLP:CLEAR"} status=${s.status}`
    );
  }
  console.log("Leaderboard:");
  for (const r of leaderboard) {
    console.log(`  ${r.wallet_address} score=${r.wilson_score} validated=${r.validated_count}`);
  }
  console.log("\nAll Sepolia end-to-end checks passed.");
  console.log(
    "Demo org wallets (addresses):\n" +
      Object.values(data.orgs)
        .map((o) => `  ${o.name.padEnd(18)} ${o.address} [${o.sector}/${o.role}]`)
        .join("\n")
  );
  console.log(
    `Import a private key from ${require("path").relative(process.cwd(), require("./lib/sepolia-demo").WALLET_FILE)} into MetaMask (on Sepolia) to try the UI as that org.`
  );
}

main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
