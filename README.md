# Decentralized CTI Sharing Network

A permissioned, blockchain-backed platform for organizations to share cyber
threat intelligence (CTI), peer-validate submissions, and earn reputation
for accurate contributions — Solidity smart contracts + IPFS (Pinata)
off-chain storage + a Python (Flask) backend + a static ethers.js frontend.

## Stack

| Layer | Tech |
|---|---|
| Smart contracts | Solidity 0.8.24, OpenZeppelin, Hardhat |
| Consensus | Whatever PoS/PoA chain you deploy to (Hardhat local net for dev, Sepolia for testnet) |
| Off-chain storage | IPFS via **Pinata** pinning API + gateway |
| Backend | **Python / Flask**, web3.py, SQLAlchemy (SQLite by default, Postgres supported), stix2 |
| Frontend | HTML + Tailwind (compiled locally with the Tailwind CLI) + ethers.js, talks to the backend for STIX/IPFS and to contracts directly via MetaMask |

## How writes are signed and verified

Submitting intel and casting votes are **wallet-signed transactions** — the
Flask backend never holds an org's private key. The flow is:

1. Frontend calls `POST /api/submissions/prepare` → backend builds the STIX
   2.1 bundle, optionally encrypts it (see Privacy below), pins it to IPFS,
   and returns the CID, keccak256 hash, and a `key_ref` (encrypted only).
2. Frontend calls `CTIThreatIntel.submitThreat(cid, hash, stixType)`
   directly from the org's MetaMask wallet.
3. Frontend calls `POST /api/submissions/confirm` with the tx hash and
   `key_ref`. The backend fetches the **transaction receipt**, confirms it
   emitted a matching `ThreatSubmitted` event from `CTIThreatIntel`, and
   indexes the on-chain values — the source of truth stays on-chain.

Voting follows the same prepare-nothing / sign / confirm pattern against
`CTIValidation.castVote`; `/api/validation/vote/confirm` verifies the
receipt emitted the matching `VoteCast` event and reads tallies from-chain.
`POST /api/orgs` likewise verifies the `OrganizationRegistered` event and
copies name / sector / role from `CTIRegistry` itself.

Sensitive HTTP actions use **EIP-191 `personal_sign` signatures**:

- `POST /api/submissions/<id>/erase` — requires a signature from the
  submitting org (or an indexed ADMIN) over
  `"CTI Network: erase submission #<id>"`.
- `POST /api/submissions/<id>/decrypt` — encrypted submissions require a
  signature from an indexed, active org whose registered `sector` matches
  the submission's `access_attribute` (`sector:Banking` ⇒ Banking org).

## Contracts

- **CTIToken.sol** — ERC20 reward token, minted only by CTIValidation.
- **CTIRegistry.sol** — permissioned org registration + roles (owner-gated;
  wire this to a real KYC step in the backend before calling it in prod).
- **CTIThreatIntel.sol** — stores `(ipfsCid, keccak256 hash, stixType)` per
  submission. Nothing bulky ever touches the chain.
- **CTIValidation.sol** — quorum-based peer voting (3 votes, 60% approval
  threshold by default), finalizes status and triggers token rewards.

Reputation itself (Wilson score interval) is computed **off-chain** in
`backend/reputation.py` from indexed vote/submission history — floating
point math is impractical and expensive on-chain, and the underlying vote
log is already immutable, so nothing is lost by computing it in Python.

## Privacy features — honest scope note

- **Attribute-gated encryption** (`backend/crypto_privacy.py`): AES-256-GCM
  envelope encryption. The payload key is wrapped with a secret derived
  (HMAC-SHA256) from the access attribute and the deployment `SECRET_KEY`,
  stored in the backend `KeyVault`, and unwrapped only for signed requests
  from orgs whose registered sector matches the policy. Gives the same
  access-control behavior as CP-ABE ("only Banking-sector orgs can read
  this") without the pairing-crypto dependency. Swap in a real CP-ABE
  library (e.g. OpenABE) if you need collusion-resistant, boolean-policy
  access control.
- **Zero-knowledge proofs**: a genuine, working Schnorr identification
  protocol (Fiat-Shamir non-interactive), exposed at `POST /api/zkp/prove`
  and `POST /api/zkp/verify` (group elements are decimal strings). Lets an
  org prove knowledge of a credential without revealing it. Uses
  illustrative (not production-audited) group parameters — swap for
  `py_ecc`/secp256k1 in production.
- **Crypto-shredding**: `KeyVault.erase()` deletes the wrapped key for a
  submission, permanently orphaning the IPFS ciphertext to satisfy GDPR
  erasure without rewriting immutable chain/IPFS history. The vault is
  persisted to `backend/key_vault.json` (override with `KEY_VAULT_PATH`),
  encrypted at rest with a key derived from `SECRET_KEY`, so keys survive
  restarts and are never stored in plaintext. The file is a stand-in for a
  real KMS (AWS KMS / Vault) in production.

## Setup

### 1. Contracts

```bash
npm install
npx hardhat node                       # terminal 1: local chain
npm run deploy:local                   # terminal 2: deploys + writes ABIs/addresses
                                        # to backend/chain_artifacts/
```

For Sepolia instead: fill in `SEPOLIA_RPC_URL` and `DEPLOYER_PRIVATE_KEY`
in `.env`, then `npm run deploy:sepolia`.

> **Chain alignment:** `backend/chain_artifacts/deployment.json` records the
> network the contracts were last deployed to (currently `sepolia` in this
> checkout). `WEB3_PROVIDER_URI` in `.env` must point at the same chain, and
> MetaMask must be on that chain too. Redeploying locally with
> `npm run deploy:local` rewrites `deployment.json` to `localhost` — set
> `WEB3_PROVIDER_URI=http://127.0.0.1:8545` to match.

### 2. IPFS (Pinata)

No local IPFS daemon is needed. Create a Pinata account, put its JWT in
`PINATA_JWT` in `.env`, and set `IPFS_GATEWAY_URL` to the gateway used for
reads (default `https://gateway.pinata.cloud/ipfs/`).

### 3. Backend

**For Mac/Linux:**
```bash
cd backend
python -m venv venv
source venv/bin/activate
pip install -r requirements.txt
cp ../.env.example ../.env
python app.py
```

**For Windows (PowerShell):**
```powershell
cd backend
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
cp ..\.env.example ..\.env
python app.py
```

### 4. Register organizations

- **Local dev (one command):** with the Hardhat node, backend, and local
  deployment running: `npm run seed:local` registers three demo orgs
  on-chain and indexes them in the backend.
- **Manual / Sepolia:** register through `CTIRegistry.registerOrganization`
  (role `ANALYST` = 1, `VALIDATOR` = 2, `ADMIN` = 3) and then
  `POST /api/orgs` with `{"wallet_address", "tx_hash"}` (or use the
  Organizations page form with the tx hash).

### Sepolia end-to-end demo

With the backend running and `.env` pointing at Sepolia, two Hardhat scripts
exercise the live deployment with throwaway demo org wallets:

```bash
npm run demo:sepolia:setup   # create + fund 4 demo wallets, register + index orgs
npm run demo:sepolia         # full submit -> vote -> reward -> decrypt/erase flow
```

`demo:sepolia:setup` writes four wallets (one Banking/ANALYST submitter and
three VALIDATOR orgs in Healthcare, Energy and Retail) to
`scripts/.sepolia-demo-wallets.json` — **gitignored; testnet only**. Import one
of those private keys into MetaMask (on Sepolia) to use the web UI as that
organization. Both scripts are idempotent and safe to re-run.

### 5. Frontend

The compiled Tailwind stylesheet is checked in at
`frontend/assets/tailwind.css`. Rebuild it after changing markup or styles:

```bash
npm run css:build     # or: npm run css:watch
```

Then serve the `frontend/` folder over HTTP (recommended, so MetaMask and
CORS behave normally):

```bash
cd frontend
python -m http.server 8000    # or any static server
```

Open `http://127.0.0.1:8000`, connect MetaMask (on the same chain the
contracts were deployed to), and submit. The API origin defaults to
`http://127.0.0.1:5000`; override it by setting `window.CTI_API_BASE`
before `assets/shared.js` loads. Allowed frontend origins are configured
server-side via `CORS_ORIGINS` in `.env`. The default list includes `null`
so double-clicking the HTML files (file://) also works, but serving over
HTTP is the better workflow.
 
## Tests

```bash
npm test                                       # Hardhat contract tests
cd backend
pip install -r requirements-dev.txt
pytest                                         # backend unit tests
```

## API summary

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/orgs` | Verify + index an org after on-chain registration (`wallet_address`, `tx_hash`) |
| GET | `/api/orgs` | List indexed orgs + token balances |
| POST | `/api/submissions/prepare` | Build STIX bundle, encrypt (optional), pin to IPFS; returns `key_ref` for encrypted |
| POST | `/api/submissions/confirm` | Verify receipt + index a confirmed on-chain submission (pass `key_ref` if encrypted) |
| GET | `/api/submissions` | List submissions (filter with `?status=`) |
| GET | `/api/submissions/<id>/verify` | Re-hash IPFS content vs. on-chain hash |
| POST | `/api/submissions/<id>/decrypt` | Return STIX bundle (signed request + sector check for encrypted) |
| POST | `/api/submissions/<id>/erase` | Crypto-shred an encrypted submission (signed by submitter or ADMIN) |
| POST | `/api/validation/vote/confirm` | Verify receipt + index a confirmed on-chain vote |
| GET | `/api/validation/<id>` | Vote counts + finalization status |
| GET | `/api/reputation/<address>` | Wilson score + token balance for an org |
| GET | `/api/reputation/leaderboard` | Top orgs by Wilson score |
| POST | `/api/zkp/prove` | Schnorr proof for a secret (`{secret}` decimal string) |
| POST | `/api/zkp/verify` | Verify a Schnorr proof (`{public_value, proof}`) |
| GET | `/api/chain-info` | Deployed addresses + ABIs, for the frontend |

## What's stubbed vs. production-real

Real: contract logic, receipt/event verification before indexing, EIP-191
signature auth on erase/decrypt, IPFS integrity verification, Wilson score
math, STIX 2.1 formatting, Schnorr ZKP, AES-GCM envelope encryption, ERC20
rewards, encrypted-at-rest key vault persistence.

Simplified for this MVP: CP-ABE → AES envelope encryption with
HMAC-derived attribute secrets (see above), KMS → encrypted local vault file
protected by `SECRET_KEY`, org onboarding KYC → manual admin call, PoS/PoA
consensus → whatever chain you point Hardhat/Web3 at (this doesn't
implement its own consensus layer, it deploys to one).
