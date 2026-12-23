import json
import secrets

from flask import Blueprint, request, jsonify

from config import Config
from models import db, ThreatSubmission, Organization
import blockchain
import ipfs_client
import stix_utils
import crypto_privacy

bp = Blueprint("submissions", __name__, url_prefix="/api/submissions")


def erase_message(onchain_id: int) -> str:
    return f"CTI Network: erase submission #{onchain_id}"


def decrypt_message(onchain_id: int) -> str:
    return f"CTI Network: decrypt submission #{onchain_id}"


@bp.route("/prepare", methods=["POST"])
def prepare_submission():
    """Step 1 of submitting: build the STIX object, optionally encrypt it
    under an attribute policy, push it to IPFS, and hand back the CID +
    keccak256 content hash + a key_ref. The frontend then calls
    CTIThreatIntel.submitThreat(cid, hash, stixType) itself, signed by the
    submitting org's own wallet - the backend never holds org private keys.

    For encrypted submissions the payload key is wrapped with a secret
    derived from the access attribute and stored in the KeyVault under a
    random key_ref; the frontend passes that key_ref back to /confirm so the
    backend can persist it alongside the indexed submission."""
    data = request.get_json(silent=True) or {}
    stix_type = data.get("stix_type")
    fields = data.get("fields") or {}
    access_attribute = data.get("access_attribute")  # e.g. "sector:Banking", or None for public

    if stix_type not in ("indicator", "malware", "campaign"):
        return jsonify({"error": "stix_type must be indicator, malware, or campaign"}), 400
    if not isinstance(fields, dict):
        return jsonify({"error": "fields must be an object"}), 400
    if access_attribute is not None:
        if not isinstance(access_attribute, str) or not access_attribute.strip() or len(access_attribute) > 100:
            return jsonify({"error": "access_attribute must be a non-empty string under 100 characters"}), 400
        access_attribute = access_attribute.strip()

    try:
        bundle_bytes = stix_utils.build_bundle(stix_type, fields)
    except Exception as exc:
        return jsonify({"error": str(exc)}), 400

    payload_ref = None
    key_ref = None
    if access_attribute:
        enc = crypto_privacy.encrypt_payload(bundle_bytes)
        attribute_secret = crypto_privacy.derive_attribute_secret(
            access_attribute, Config.SECRET_KEY
        )
        wrapped_key = crypto_privacy.wrap_key_for_attribute(enc["key"], attribute_secret)
        key_ref = secrets.token_hex(16)
        crypto_privacy.key_vault.store_key(key_ref, wrapped_key)
        upload_bytes = enc["nonce"] + enc["ciphertext"]
        payload_ref = access_attribute
    else:
        upload_bytes = bundle_bytes

    try:
        result = ipfs_client.add_bytes(upload_bytes, filename=f"{stix_type}.stix.json")
    except ipfs_client.IPFSError as exc:
        if key_ref:
            crypto_privacy.key_vault.erase(key_ref)
        return jsonify({"error": str(exc)}), 502
    except Exception as exc:
        if key_ref:
            crypto_privacy.key_vault.erase(key_ref)
        return jsonify({"error": str(exc)}), 502

    return jsonify({
        "ipfs_cid": result["cid"],
        "content_hash": result["content_hash"],
        "size": result["size"],
        "encrypted": bool(access_attribute),
        "access_attribute": payload_ref,
        "key_ref": key_ref,
        "next_step": "Call CTIThreatIntel.submitThreat(ipfs_cid, content_hash, stix_type) "
                     "from the submitting org's wallet, then POST the result here to /confirm.",
    }), 200


@bp.route("/confirm", methods=["POST"])
def confirm_submission():
    """Step 2: after the on-chain submitThreat tx confirms, verify the receipt
    actually emitted the matching ThreatSubmitted event and index it here."""
    data = request.get_json(silent=True) or {}
    required = ["submitter_address", "ipfs_cid", "content_hash", "stix_type", "tx_hash"]
    missing = [f for f in required if data.get(f) is None]
    if missing:
        return jsonify({"error": f"Missing fields: {', '.join(missing)}"}), 400

    try:
        onchain = blockchain.verify_submission_tx(
            data["tx_hash"],
            expected_submitter=data["submitter_address"],
            expected_ipfs_cid=data["ipfs_cid"],
            expected_content_hash=data["content_hash"],
            expected_stix_type=data["stix_type"],
        )
    except blockchain.ChainError as exc:
        return jsonify({"error": str(exc)}), 400

    onchain_id = onchain["onchain_id"]
    if data.get("onchain_id") is not None and str(data["onchain_id"]) != str(onchain_id):
        return jsonify({"error": "onchain_id does not match the on-chain event"}), 400

    if ThreatSubmission.query.filter_by(onchain_id=onchain_id).first():
        return jsonify({"error": "Already indexed"}), 409

    access_attribute = data.get("access_attribute") or None
    key_ref = data.get("key_ref") or None
    if access_attribute and not key_ref:
        return jsonify({"error": "Encrypted submission is missing key_ref from /prepare"}), 400
    if key_ref and not access_attribute:
        return jsonify({"error": "key_ref supplied for a public submission"}), 400
    if key_ref and crypto_privacy.key_vault.get_key(key_ref) is None:
        return jsonify({"error": "Unknown key_ref - call /prepare again"}), 400

    submission = ThreatSubmission(
        onchain_id=onchain_id,
        submitter_address=onchain["submitter"],
        ipfs_cid=onchain["ipfs_cid"],
        content_hash=onchain["content_hash"],
        stix_type=onchain["stix_type"],
        tx_hash=onchain["tx_hash"],
        status="PENDING",
        access_attribute=access_attribute,
        key_ref=key_ref,
    )
    db.session.add(submission)
    db.session.commit()
    return jsonify({"id": submission.id, "onchain_id": submission.onchain_id}), 201


@bp.route("", methods=["GET"])
def list_submissions():
    status = request.args.get("status")
    query = ThreatSubmission.query
    if status:
        query = query.filter_by(status=status.upper())
    submissions = query.order_by(ThreatSubmission.created_at.desc()).all()
    return jsonify([_serialize(s) for s in submissions])


@bp.route("/<int:onchain_id>/verify", methods=["GET"])
def verify_submission(onchain_id):
    """Tamper-proof audit check: re-fetch the payload from IPFS and confirm
    it still hashes to what's recorded on-chain."""
    submission = ThreatSubmission.query.filter_by(onchain_id=onchain_id).first_or_404()
    try:
        intact = ipfs_client.verify_integrity(submission.ipfs_cid, submission.content_hash)
    except ipfs_client.IPFSError as exc:
        return jsonify({"error": str(exc)}), 502
    return jsonify({"onchain_id": onchain_id, "integrity_intact": intact})


def _find_org(address: str):
    return Organization.query.filter(
        db.func.lower(Organization.wallet_address) == address.lower()
    ).first()


def _can_manage(submission: ThreatSubmission, signer: str) -> bool:
    """Submitter, or an indexed active ADMIN, may manage a submission's key."""
    if submission.submitter_address.lower() == signer.lower():
        return True
    org = _find_org(signer)
    return bool(org and org.active and str(org.role).upper() == "ADMIN")


@bp.route("/<int:onchain_id>/erase", methods=["POST"])
def erase_submission(onchain_id):
    """GDPR crypto-shredding: delete the wrapped key for an encrypted
    submission. Requires an EIP-191 signature from the submitting org's
    wallet (or an indexed ADMIN) - message: "CTI Network: erase submission #<id>"."""
    submission = ThreatSubmission.query.filter_by(onchain_id=onchain_id).first_or_404()
    if not submission.access_attribute or not submission.key_ref:
        return jsonify({"error": "Submission was not encrypted - nothing to shred"}), 400

    data = request.get_json(silent=True) or {}
    try:
        signer = blockchain.verify_wallet_signature(
            data.get("address") or "", erase_message(onchain_id), data.get("signature") or ""
        )
    except blockchain.SignatureError as exc:
        return jsonify({"error": str(exc)}), 401

    if not _can_manage(submission, signer):
        return jsonify({"error": "Only the submitting organization or an indexed ADMIN can erase this key"}), 403

    erased = crypto_privacy.key_vault.erase(submission.key_ref)
    return jsonify({"onchain_id": onchain_id, "key_erased": erased})


@bp.route("/<int:onchain_id>/decrypt", methods=["POST"])
def decrypt_submission(onchain_id):
    """Return the STIX bundle for a submission. Public submissions are
    readable by anyone; encrypted ones require an EIP-191 signature from an
    indexed active org whose sector matches the access attribute
    (e.g. attribute "sector:Banking" => org.sector == "Banking").
    Message: "CTI Network: decrypt submission #<id>"."""
    submission = ThreatSubmission.query.filter_by(onchain_id=onchain_id).first_or_404()
    data = request.get_json(silent=True) or {}

    payload_key = None
    if submission.access_attribute:
        try:
            signer = blockchain.verify_wallet_signature(
                data.get("address") or "", decrypt_message(onchain_id), data.get("signature") or ""
            )
        except blockchain.SignatureError as exc:
            return jsonify({"error": str(exc)}), 401

        org = _find_org(signer)
        if not org or not org.active:
            return jsonify({"error": "Signer is not an indexed active organization"}), 403
        if f"sector:{org.sector}" != submission.access_attribute:
            return jsonify({"error": f"Attribute policy {submission.access_attribute} does not match your organization sector"}), 403
        if not submission.key_ref:
            return jsonify({"error": "Encryption key has been erased"}), 410
        wrapped = crypto_privacy.key_vault.get_key(submission.key_ref)
        if wrapped is None:
            return jsonify({"error": "Encryption key is unavailable (crypto-shredded)"}), 410
        attribute_secret = crypto_privacy.derive_attribute_secret(
            submission.access_attribute, Config.SECRET_KEY
        )
        try:
            payload_key = crypto_privacy.unwrap_key_for_attribute(wrapped, attribute_secret)
        except Exception:
            return jsonify({"error": "Could not unwrap the submission key"}), 500

    try:
        raw = ipfs_client.get_bytes(submission.ipfs_cid)
    except ipfs_client.IPFSError as exc:
        return jsonify({"error": str(exc)}), 502

    if submission.access_attribute:
        try:
            plaintext = crypto_privacy.decrypt_payload(payload_key, raw[:12], raw[12:])
        except Exception:
            return jsonify({"error": "Decryption failed - ciphertext or key is invalid"}), 500
    else:
        plaintext = raw

    try:
        stix = json.loads(plaintext.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        stix = None

    return jsonify({
        "onchain_id": onchain_id,
        "encrypted": bool(submission.access_attribute),
        "access_attribute": submission.access_attribute,
        "stix": stix,
        "content": None if stix is not None else plaintext.decode("utf-8", errors="replace"),
    })


def _serialize(s: ThreatSubmission) -> dict:
    return {
        "onchain_id": s.onchain_id,
        "submitter_address": s.submitter_address,
        "ipfs_cid": s.ipfs_cid,
        "content_hash": s.content_hash,
        "stix_type": s.stix_type,
        "status": s.status,
        "encrypted": bool(s.access_attribute),
        "access_attribute": s.access_attribute,
        "ipfs_url": ipfs_client.gateway_url(s.ipfs_cid),
        "created_at": s.created_at.isoformat(),
    }
