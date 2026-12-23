"""
web3.py integration layer.

Loads ABI + deployed addresses written by scripts/deploy.js into
backend/chain_artifacts/, and exposes thin wrappers around the four
contracts (CTIToken, CTIRegistry, CTIThreatIntel, CTIValidation).

Two usage patterns are supported:
  - Read calls (view/pure functions) + receipt verification work with just a
    provider connection.
  - Write calls (submitting a threat, voting, registering an org) are signed
    client-side by the org's own wallet (MetaMask, via ethers.js in the
    frontend) and the resulting tx hash is sent to the backend, which
    verifies the transaction receipt + emitted event before indexing.
    `send_as_backend()` exists for admin/seed scripts where the backend
    holds a funded key.
"""
import json
import os
from functools import lru_cache

from eth_account import Account
from eth_account.messages import encode_defunct
from web3 import Web3
from web3.middleware import ExtraDataToPOAMiddleware

from config import Config

ROLE_NAMES = {0: "NONE", 1: "ANALYST", 2: "VALIDATOR", 3: "ADMIN"}


class ChainError(Exception):
    pass


class SignatureError(Exception):
    pass


@lru_cache(maxsize=1)
def get_web3() -> Web3:
    w3 = Web3(Web3.HTTPProvider(Config.WEB3_PROVIDER_URI))
    # PoA middleware needed for Hardhat/Sepolia-style chains with extraData > 32 bytes
    w3.middleware_onion.inject(ExtraDataToPOAMiddleware, layer=0)
    if not w3.is_connected():
        raise ChainError(
            f"Could not connect to node at {Config.WEB3_PROVIDER_URI}. "
            "Run `npx hardhat node` (local) or check WEB3_PROVIDER_URI."
        )
    return w3


def _load_artifact(name: str) -> dict:
    path = os.path.join(Config.CHAIN_ARTIFACTS_DIR, f"{name}.json")
    if not os.path.exists(path):
        raise ChainError(
            f"Missing {path}. Run `npm run deploy:local` (or deploy:sepolia) "
            "from the project root first - it writes ABIs + addresses here."
        )
    with open(path) as f:
        return json.load(f)


@lru_cache(maxsize=1)
def _deployment() -> dict:
    path = os.path.join(Config.CHAIN_ARTIFACTS_DIR, "deployment.json")
    if not os.path.exists(path):
        raise ChainError("Missing deployment.json - contracts not deployed yet.")
    with open(path) as f:
        return json.load(f)


@lru_cache(maxsize=4)
def get_contract(name: str):
    w3 = get_web3()
    artifact = _load_artifact(name)
    address = _deployment()["contracts"][name]
    return w3.eth.contract(address=Web3.to_checksum_address(address), abi=artifact["abi"])


def send_as_backend(contract_name: str, fn_name: str, *args):
    """Sign and send a transaction using the backend's own funded key.
    Intended for local dev/admin flows (e.g. onboarding an org after
    off-chain KYC). Client-facing writes (submit/vote) should be signed
    by the org's own wallet in the browser instead."""
    if not Config.BACKEND_PRIVATE_KEY:
        raise ChainError("BACKEND_PRIVATE_KEY not set in environment.")

    w3 = get_web3()
    contract = get_contract(contract_name)
    account = w3.eth.account.from_key(Config.BACKEND_PRIVATE_KEY)

    fn = getattr(contract.functions, fn_name)(*args)
    tx = fn.build_transaction({
        "from": account.address,
        "nonce": w3.eth.get_transaction_count(account.address),
    })
    signed = account.sign_transaction(tx)
    tx_hash = w3.eth.send_raw_transaction(signed.raw_transaction)
    receipt = w3.eth.wait_for_transaction_receipt(tx_hash)
    return receipt


# --- Reads -----------------------------------------------------------------

def get_submission_onchain(submission_id: int) -> dict:
    contract = get_contract("CTIThreatIntel")
    sub = contract.functions.getSubmission(submission_id).call()
    return {
        "submitter": sub[0],
        "ipfs_cid": sub[1],
        "content_hash": Web3.to_hex(sub[2]) if isinstance(sub[2], (bytes, bytearray)) else (sub[2] if str(sub[2]).startswith("0x") else f"0x{sub[2]}"),
        "stix_type": sub[3],
        "timestamp": sub[4],
        "status": ["PENDING", "VALIDATED", "REJECTED"][sub[5]],
    }


def get_vote_counts(submission_id: int) -> dict:
    contract = get_contract("CTIValidation")
    approve = contract.functions.approveCount(submission_id).call()
    reject = contract.functions.rejectCount(submission_id).call()
    finalized = contract.functions.finalized(submission_id).call()
    return {"approve": approve, "reject": reject, "finalized": finalized}


def is_active_member(address: str) -> bool:
    contract = get_contract("CTIRegistry")
    return contract.functions.isActiveMember(Web3.to_checksum_address(address)).call()


def get_org_onchain(address: str) -> dict:
    contract = get_contract("CTIRegistry")
    checksum = Web3.to_checksum_address(address)
    name, sector, role, active, joined_at = contract.functions.organizations(checksum).call()
    return {
        "wallet_address": checksum,
        "name": name,
        "sector": sector,
        "role": ROLE_NAMES.get(int(role), "NONE"),
        "active": bool(active),
        "joined_at": int(joined_at),
    }


def token_balance(address: str) -> float:
    contract = get_contract("CTIToken")
    raw = contract.functions.balanceOf(Web3.to_checksum_address(address)).call()
    return raw / 1e18


# --- Receipt / event verification ------------------------------------------

def _normalize_tx_hash(tx_hash: str) -> str:
    if not isinstance(tx_hash, str) or not tx_hash.startswith("0x") or len(tx_hash) != 66:
        raise ChainError("Invalid transaction hash.")
    try:
        int(tx_hash, 16)
    except ValueError as exc:
        raise ChainError("Invalid transaction hash.") from exc
    return tx_hash


def _normalize_hash(value: str) -> str:
    if not isinstance(value, str) or not value:
        raise ChainError("Invalid content hash.")
    value = value.lower()
    return value if value.startswith("0x") else f"0x{value}"


def _successful_receipt(tx_hash: str):
    w3 = get_web3()
    tx_hash = _normalize_tx_hash(tx_hash)
    try:
        receipt = w3.eth.get_transaction_receipt(tx_hash)
    except Exception as exc:  # TransactionNotFound or transport errors
        raise ChainError(f"Could not fetch transaction receipt: {exc}") from exc
    if receipt is None:
        raise ChainError("Transaction has not been mined yet.")
    if receipt.get("status") != 1:
        raise ChainError("Transaction reverted on-chain.")
    return receipt


def _event_logs(contract, event_name: str, receipt) -> list:
    """Return decoded events of `event_name` emitted by `contract` in receipt."""
    event = getattr(contract.events, event_name)()
    contract_address = contract.address.lower()
    decoded = []
    for log in receipt.get("logs", []):
        log_address = log.get("address") if isinstance(log, dict) else getattr(log, "address", None)
        if not log_address or str(log_address).lower() != contract_address:
            continue
        try:
            decoded.append(event.process_log(log))
        except Exception:
            continue
    return decoded


def verify_submission_tx(
    tx_hash: str,
    expected_submitter: str | None = None,
    expected_ipfs_cid: str | None = None,
    expected_content_hash: str | None = None,
    expected_stix_type: str | None = None,
) -> dict:
    """Confirm a mined transaction really called CTIThreatIntel.submitThreat
    with the supplied data, and return the on-chain event fields."""
    receipt = _successful_receipt(tx_hash)
    contract = get_contract("CTIThreatIntel")
    events = _event_logs(contract, "ThreatSubmitted", receipt)
    if not events:
        raise ChainError("Transaction did not call CTIThreatIntel.submitThreat.")
    for ev in events:
        args = ev["args"]
        submitter = args["submitter"]
        ipfs_cid = args["ipfsCid"]
        content_hash = Web3.to_hex(args["contentHash"])
        stix_type = args["stixType"]
        if expected_submitter and submitter.lower() != expected_submitter.lower():
            continue
        if expected_ipfs_cid and ipfs_cid != expected_ipfs_cid:
            continue
        if expected_content_hash and content_hash.lower() != _normalize_hash(expected_content_hash):
            continue
        if expected_stix_type and stix_type != expected_stix_type:
            continue
        return {
            "onchain_id": int(args["id"]),
            "submitter": submitter,
            "ipfs_cid": ipfs_cid,
            "content_hash": content_hash,
            "stix_type": stix_type,
            "tx_hash": Web3.to_hex(receipt["transactionHash"]),
        }
    raise ChainError("On-chain submission event does not match the supplied data.")


def verify_vote_tx(
    tx_hash: str,
    expected_submission_id: int,
    expected_voter: str,
    expected_approve: bool,
) -> dict:
    """Confirm a mined transaction really cast the supplied vote."""
    receipt = _successful_receipt(tx_hash)
    contract = get_contract("CTIValidation")
    events = _event_logs(contract, "VoteCast", receipt)
    for ev in events:
        args = ev["args"]
        if (
            int(args["submissionId"]) == int(expected_submission_id)
            and args["voter"].lower() == str(expected_voter).lower()
            and bool(args["approve"]) == bool(expected_approve)
        ):
            return {
                "submission_id": int(args["submissionId"]),
                "voter": args["voter"],
                "approve": bool(args["approve"]),
                "tx_hash": Web3.to_hex(receipt["transactionHash"]),
            }
    raise ChainError("Transaction did not cast the supplied vote on-chain.")


def verify_org_registration_tx(tx_hash: str, expected_org: str) -> dict:
    """Confirm a mined transaction registered `expected_org` in CTIRegistry,
    then return the org's authoritative on-chain details."""
    if not Web3.is_address(expected_org):
        raise ChainError("Invalid organization address.")
    receipt = _successful_receipt(tx_hash)
    contract = get_contract("CTIRegistry")
    events = _event_logs(contract, "OrganizationRegistered", receipt)
    if not any(ev["args"]["org"].lower() == expected_org.lower() for ev in events):
        raise ChainError("Transaction did not register this organization on-chain.")
    org = get_org_onchain(expected_org)
    if not org["active"]:
        raise ChainError("Organization is not active on-chain.")
    org["tx_hash"] = Web3.to_hex(receipt["transactionHash"])
    return org


# --- Wallet signature verification (EIP-191 personal_sign) -----------------

def verify_wallet_signature(address: str, message: str, signature: str) -> str:
    """Recover the signer of a personal_sign message and require it to equal
    `address`. Returns the checksummed signer address."""
    if not isinstance(address, str) or not Web3.is_address(address):
        raise SignatureError("Invalid or missing wallet address.")
    if not isinstance(signature, str) or not signature.startswith("0x"):
        raise SignatureError("Missing or invalid wallet signature.")
    try:
        recovered = Account.recover_message(encode_defunct(text=message), signature=signature)
    except Exception as exc:
        raise SignatureError("Signature could not be verified.") from exc
    if recovered.lower() != address.lower():
        raise SignatureError("Signature does not match the supplied wallet address.")
    return Web3.to_checksum_address(recovered)
