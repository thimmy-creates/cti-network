"""
Privacy & security features: attribute-gated encryption, zero-knowledge
proofs, and crypto-shredding.

Honesty note on scope: production-grade Attribute-Based Encryption (CP-ABE)
uses pairing-based cryptography (e.g. the OpenABE / Charm-Crypto libraries),
which is heavy and out of scope here. What's implemented below is a
*functionally equivalent but simplified* attribute gate: content is encrypted
once with AES-256-GCM, and the payload key is wrapped with a secret derived
from the submission's access attribute (e.g. "sector:Banking") and the
deployment's master secret. Only orgs whose registered sector matches the
policy can unwrap the key (see routes/submissions.py -> /decrypt).

The zero-knowledge proof is a real, working scheme: a Schnorr identification
protocol made non-interactive via Fiat-Shamir. It lets an org prove it holds
a specific secret without revealing the secret itself.

Crypto-shredding: to satisfy GDPR's right to erasure without rewriting
immutable blockchain/IPFS history, we delete the wrapped key material for a
submission from the KeyVault. The ciphertext stays on IPFS forever, but
becomes permanently unrecoverable noise.
"""
import hashlib
import hmac
import json
import os
import secrets
import tempfile
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from config import Config

# --- Attribute-gated (envelope) encryption -----------------------------

def encrypt_payload(plaintext: bytes) -> dict:
    """Encrypt payload once with a fresh AES-256-GCM key."""
    key = AESGCM.generate_key(bit_length=256)
    nonce = os.urandom(12)
    ciphertext = AESGCM(key).encrypt(nonce, plaintext, associated_data=None)
    return {"key": key, "nonce": nonce, "ciphertext": ciphertext}


def decrypt_payload(key: bytes, nonce: bytes, ciphertext: bytes) -> bytes:
    return AESGCM(key).decrypt(nonce, ciphertext, associated_data=None)


def derive_attribute_secret(attribute: str, master_secret: str) -> bytes:
    """Derive the per-attribute wrapping secret from the deployment master
    secret. Orgs whose registered sector maps to `attribute` (e.g.
    "sector:Banking") are the only ones the API will unwrap for; the master
    secret itself never leaves the backend."""
    return hmac.new(
        master_secret.encode("utf-8"),
        f"cti-attribute:{attribute}".encode("utf-8"),
        hashlib.sha256,
    ).digest()


def wrap_key_for_attribute(payload_key: bytes, attribute_secret: bytes) -> bytes:
    """Wrap the payload's AES key with a key derived from the attribute
    secret. Only holders of that attribute secret can unwrap it."""
    wrapping_key = _derive_key(attribute_secret)
    nonce = os.urandom(12)
    wrapped = AESGCM(wrapping_key).encrypt(nonce, payload_key, associated_data=None)
    return nonce + wrapped  # prepend nonce for storage/transport


def unwrap_key_for_attribute(wrapped: bytes, attribute_secret: bytes) -> bytes:
    wrapping_key = _derive_key(attribute_secret)
    nonce, wrapped_key = wrapped[:12], wrapped[12:]
    return AESGCM(wrapping_key).decrypt(nonce, wrapped_key, associated_data=None)


def _derive_key(secret: bytes) -> bytes:
    digest = hashes.Hash(hashes.SHA256())
    digest.update(secret)
    return digest.finalize()


# --- Zero-knowledge proof: Schnorr identification (Fiat-Shamir NIZK) ---
# Working over a safe prime group. For production use a well-audited
# library (e.g. py_ecc over secp256k1) instead of hand-rolled parameters;
# these are illustrative but follow the correct Schnorr construction.

_P = 0xFFFFFFFFFFFFFFFFC90FDAA22168C234C4C6628B80DC1CD129024E088A67CC74020BBEA63B139B22514A08798E3404DDEF9519B3CD3A431B302B0A6DF25F14374FE1356D6D51C245E485B576625E7EC6F44C42E9A637ED6B0BFF5CB6F406B7EDEE386BFB5A899FA5AE9F24117C4B1FE649286651ECE45B3DC2007CB8A163BF0598DA48361C55D39A69163FA8FD24CF5F83655D23DCA3AD961C62F356208552BB9ED529077096966D670C354E4ABC9804F1746C08CA18217C32905E462E36CE3BE39E772C180E86039B2783A2EC07A28FB5C55DF06F4C52C9DE2BCBF6955817183995497CEA956AE515D2261898FA051015728E5A8AACAA68FFFFFFFFFFFFFFFF
_G = 2

# Public alias so routes can range-check proof components.
GROUP_PRIME = _P


def generate_secret() -> int:
    """The org's private witness, e.g. a hashed credential. Never transmitted."""
    return secrets.randbelow(_P - 2) + 1


def public_commitment(secret: int) -> int:
    """The public value derivable from the secret - safe to publish/store
    on-chain as the org's registered ZKP identity."""
    return pow(_G, secret, _P)


def prove_knowledge(secret: int) -> dict:
    """Non-interactive Schnorr proof that the prover knows `secret` such
    that public_commitment(secret) == g^secret mod p, without revealing it."""
    r = secrets.randbelow(_P - 2) + 1
    commitment = pow(_G, r, _P)                    # t = g^r
    challenge = _fiat_shamir_challenge(commitment)  # c = H(t)
    response = (r + challenge * secret) % (_P - 1)  # s = r + c*x
    return {"commitment": commitment, "response": response}


def verify_knowledge(public_value: int, proof: dict) -> bool:
    challenge = _fiat_shamir_challenge(proof["commitment"])
    lhs = pow(_G, proof["response"], _P)
    rhs = (proof["commitment"] * pow(public_value, challenge, _P)) % _P
    return lhs == rhs


def _fiat_shamir_challenge(commitment: int) -> int:
    digest = hashes.Hash(hashes.SHA256())
    digest.update(str(commitment).encode())
    return int.from_bytes(digest.finalize(), "big") % _P


# --- Crypto-shredding ----------------------------------------------------

class KeyVault:
    """Persisted store for wrapped submission keys.

    Keys are encrypted at rest with AES-256-GCM under a key derived from the
    deployment's SECRET_KEY, so the vault file on disk never contains raw key
    material. `erase()` deletes the entry - the ciphertext on IPFS becomes
    permanently unrecoverable (GDPR crypto-shredding).

    In production swap this for a real KMS (AWS KMS / HashiCorp Vault) with
    the same `store_key` / `get_key` / `erase` semantics.
    """

    def __init__(self, path: str | None = None, master_secret: str | None = None):
        self._path = Path(path) if path else None
        if self._path is not None and not master_secret:
            raise ValueError("KeyVault requires master_secret to persist to disk")
        self._master = master_secret.encode("utf-8") if master_secret else None
        self._store: dict[str, bytes] = {}
        self._load()

    def _vault_key(self) -> bytes:
        return hashlib.sha256(b"cti-keyvault:" + self._master).digest()

    def _load(self) -> None:
        if self._path is None or not self._path.exists():
            return
        raw = self._path.read_text(encoding="utf-8").strip()
        if not raw:
            return
        try:
            blob = json.loads(raw)
            aesgcm = AESGCM(self._vault_key())
            entries = {}
            for ref, enc_hex in blob.get("entries", {}).items():
                data = bytes.fromhex(enc_hex)
                entries[ref] = aesgcm.decrypt(data[:12], data[12:], associated_data=None)
            self._store = entries
        except (ValueError, KeyError, InvalidTag, TypeError) as exc:
            raise ValueError(
                f"Could not unlock key vault at {self._path}: {exc}"
            ) from exc

    def _save(self) -> None:
        if self._path is None:
            return
        self._path.parent.mkdir(parents=True, exist_ok=True)
        aesgcm = AESGCM(self._vault_key())
        entries = {}
        for ref, key in self._store.items():
            nonce = os.urandom(12)
            entries[ref] = (nonce + aesgcm.encrypt(nonce, key, associated_data=None)).hex()
        payload = json.dumps({"version": 1, "entries": entries}, indent=2)
        fd, tmp_path = tempfile.mkstemp(dir=str(self._path.parent), suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(payload)
            os.replace(tmp_path, self._path)
        except BaseException:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
            raise

    def store_key(self, submission_ref: str, key: bytes) -> None:
        self._store[submission_ref] = key
        self._save()

    def get_key(self, submission_ref: str) -> bytes | None:
        return self._store.get(submission_ref)

    def erase(self, submission_ref: str) -> bool:
        """GDPR 'right to be forgotten': delete the key. The ciphertext on
        IPFS is untouched (IPFS/blockchain data is immutable) but is now
        permanently unrecoverable, satisfying erasure without needing to
        rewrite chain history."""
        erased = self._store.pop(submission_ref, None) is not None
        if erased:
            self._save()
        return erased


key_vault = KeyVault(Config.KEY_VAULT_PATH, Config.SECRET_KEY)
