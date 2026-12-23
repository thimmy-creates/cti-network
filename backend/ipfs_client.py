"""
IPFS integration via the Pinata pinning API.

Large payloads (STIX bundles, malware samples, raw JSON logs) never touch
the blockchain directly - they're pinned to IPFS through Pinata, and only
the resulting CID + a keccak256 hash of the bytes go on-chain (see
blockchain.py / CTIThreatIntel.submitThreat). This keeps gas costs low and
keeps the chain from bloating, while still giving every participant a way
to verify the off-chain content matches what was originally submitted.

Raw HTTP calls via `requests` keep the dependency surface small (no Kubo
daemon or ipfshttpclient needed). Content is read back through
IPFS_GATEWAY_URL, which defaults to Pinata's public gateway.
"""
import io
import requests
from web3 import Web3

from config import Config


class IPFSError(Exception):
    pass


def _pinata_headers() -> dict:
    jwt = Config.PINATA_JWT
    if not jwt:
        raise IPFSError("PINATA_JWT environment variable is not set. Cannot use Pinata API.")
    return {"Authorization": f"Bearer {jwt}"}


def add_bytes(data: bytes, filename: str = "payload.json") -> dict:
    """Add raw bytes to IPFS via Pinata API."""
    try:
        resp = requests.post(
            "https://api.pinata.cloud/pinning/pinFileToIPFS",
            files={"file": (filename, io.BytesIO(data))},
            headers=_pinata_headers(),
            timeout=30,
        )
        resp.raise_for_status()
    except requests.RequestException as exc:
        raise IPFSError(
            f"Could not reach Pinata API. "
            f"({exc})"
        ) from exc

    result = resp.json()
    content_hash = Web3.to_hex(Web3.keccak(data))
    return {"cid": result["IpfsHash"], "size": result.get("PinSize"), "content_hash": content_hash}


def get_bytes(cid: str) -> bytes:
    try:
        url = gateway_url(cid)
        resp = requests.get(url, timeout=30)
        resp.raise_for_status()
    except requests.RequestException as exc:
        raise IPFSError(f"Could not fetch CID {cid} from IPFS gateway: {exc}") from exc
    return resp.content


def gateway_url(cid: str) -> str:
    return f"{Config.IPFS_GATEWAY_URL.rstrip('/')}/{cid}"


def verify_integrity(cid: str, expected_hash: str) -> bool:
    """Re-fetch content from IPFS and confirm it still hashes to what's
    recorded on-chain - this is the tamper-proof audit check."""
    data = get_bytes(cid)
    actual_hash = Web3.to_hex(Web3.keccak(data))
    if not expected_hash.startswith("0x"):
        expected_hash = "0x" + expected_hash
    return actual_hash.lower() == expected_hash.lower()
