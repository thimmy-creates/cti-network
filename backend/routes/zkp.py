"""HTTP surface for the Schnorr zero-knowledge identification scheme.

Exposes prove/verify endpoints over decimal strings (the group elements are
~2048-bit integers, well beyond JavaScript's safe-integer range). The secret
is the org's private witness and is never returned or stored; only the
commitment (`public_value`) and proof are. Demonstrator endpoints: a real
deployment would bind public_value to an org's on-chain identity and use
audited group parameters (see crypto_privacy.py).
"""
from flask import Blueprint, request, jsonify

import crypto_privacy

bp = Blueprint("zkp", __name__, url_prefix="/api/zkp")

P = crypto_privacy.GROUP_PRIME


def _parse_int(value, name: str) -> int:
    if isinstance(value, bool) or value is None:
        raise ValueError(f"{name} must be a base-10 integer string")
    try:
        return int(str(value), 10)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be a base-10 integer string") from exc


@bp.route("/prove", methods=["POST"])
def prove():
    data = request.get_json(silent=True) or {}
    try:
        secret = _parse_int(data.get("secret"), "secret")
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    if not (1 <= secret < P - 1):
        return jsonify({"error": "secret is out of range"}), 400

    public_value = crypto_privacy.public_commitment(secret)
    proof = crypto_privacy.prove_knowledge(secret)
    return jsonify({
        "public_value": str(public_value),
        "proof": {
            "commitment": str(proof["commitment"]),
            "response": str(proof["response"]),
        },
    })


@bp.route("/verify", methods=["POST"])
def verify():
    data = request.get_json(silent=True) or {}
    proof = data.get("proof") or {}
    if not isinstance(proof, dict):
        return jsonify({"error": "proof must be an object"}), 400
    try:
        public_value = _parse_int(data.get("public_value"), "public_value")
        commitment = _parse_int(proof.get("commitment"), "proof.commitment")
        response = _parse_int(proof.get("response"), "proof.response")
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    # Bound every exponent/base so /verify cannot be abused as a slow pow() oracle.
    if not (0 < public_value < P) or not (0 < commitment < P) or not (0 < response < P - 1):
        return jsonify({"error": "proof values are out of range"}), 400

    valid = crypto_privacy.verify_knowledge(
        public_value, {"commitment": commitment, "response": response}
    )
    return jsonify({"valid": bool(valid)})
