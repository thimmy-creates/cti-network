import pytest
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

import crypto_privacy as cp


def test_encrypt_decrypt_roundtrip():
    enc = cp.encrypt_payload(b"hello threat intel")
    assert cp.decrypt_payload(enc["key"], enc["nonce"], enc["ciphertext"]) == b"hello threat intel"
    assert enc["ciphertext"] != b"hello threat intel"


def test_decrypt_with_wrong_key_fails():
    enc = cp.encrypt_payload(b"sensitive")
    other_key = AESGCM.generate_key(bit_length=256)
    with pytest.raises(InvalidTag):
        cp.decrypt_payload(other_key, enc["nonce"], enc["ciphertext"])


def test_attribute_key_wrap_roundtrip_and_policy_isolation():
    payload_key = AESGCM.generate_key(bit_length=256)
    banking = cp.derive_attribute_secret("sector:Banking", "master-secret")
    healthcare = cp.derive_attribute_secret("sector:Healthcare", "master-secret")

    wrapped = cp.wrap_key_for_attribute(payload_key, banking)
    assert cp.unwrap_key_for_attribute(wrapped, banking) == payload_key

    with pytest.raises(InvalidTag):
        cp.unwrap_key_for_attribute(wrapped, healthcare)

    # Different master secret => different attribute secret.
    assert banking != cp.derive_attribute_secret("sector:Banking", "other-master")


def test_schnorr_proof_verifies_and_rejects_tampering():
    secret = cp.generate_secret()
    public_value = cp.public_commitment(secret)
    proof = cp.prove_knowledge(secret)

    assert cp.verify_knowledge(public_value, proof)
    assert not cp.verify_knowledge(public_value + 1, proof)
    tampered = {
        "commitment": proof["commitment"],
        "response": (proof["response"] + 1) % (cp.GROUP_PRIME - 1),
    }
    assert not cp.verify_knowledge(public_value, tampered)


def test_key_vault_persists_encrypted_keys_and_erases(tmp_path):
    path = tmp_path / "vault.json"
    vault = cp.KeyVault(str(path), "unit-test-secret")
    key = b"\x01" * 32
    vault.store_key("ref-1", key)

    raw = path.read_text(encoding="utf-8")
    assert "ref-1" in raw  # reference is listed...
    assert key.hex() not in raw  # ...but key material is encrypted at rest

    reloaded = cp.KeyVault(str(path), "unit-test-secret")
    assert reloaded.get_key("ref-1") == key

    assert reloaded.erase("ref-1") is True
    assert reloaded.erase("ref-1") is False

    after_erase = cp.KeyVault(str(path), "unit-test-secret")
    assert after_erase.get_key("ref-1") is None


def test_key_vault_rejects_wrong_secret(tmp_path):
    path = tmp_path / "vault.json"
    cp.KeyVault(str(path), "right-secret").store_key("ref", b"k" * 32)
    with pytest.raises(ValueError):
        cp.KeyVault(str(path), "wrong-secret")
