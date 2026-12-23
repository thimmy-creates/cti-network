from flask import Blueprint, request, jsonify

from models import db, Organization
import blockchain

bp = Blueprint("orgs", __name__, url_prefix="/api/orgs")


@bp.route("", methods=["POST"])
def register_org():
    """Index an organization after it's been approved on-chain via
    CTIRegistry.registerOrganization. The backend verifies the transaction
    receipt actually registered this address, then reads name / sector / role
    from the chain itself (source of truth) before indexing."""
    data = request.get_json(silent=True) or {}
    required = ["wallet_address", "tx_hash"]
    missing = [f for f in required if not data.get(f)]
    if missing:
        return jsonify({"error": f"Missing fields: {', '.join(missing)}"}), 400

    try:
        onchain = blockchain.verify_org_registration_tx(data["tx_hash"], data["wallet_address"])
    except blockchain.ChainError as exc:
        return jsonify({"error": str(exc)}), 400

    if onchain["role"] == "NONE":
        return jsonify({"error": "Organization has no role on-chain"}), 409

    existing = Organization.query.filter(
        db.func.lower(Organization.wallet_address) == onchain["wallet_address"].lower()
    ).first()
    if existing:
        return jsonify({"error": "Already indexed"}), 409

    org = Organization(
        wallet_address=onchain["wallet_address"],
        name=onchain["name"],
        sector=onchain["sector"],
        role=onchain["role"],
        active=onchain["active"],
    )
    db.session.add(org)
    db.session.commit()
    return jsonify({"id": org.id, "wallet_address": org.wallet_address}), 201


@bp.route("", methods=["GET"])
def list_orgs():
    orgs = Organization.query.order_by(Organization.created_at.desc()).all()
    result = []
    for o in orgs:
        try:
            balance = blockchain.token_balance(o.wallet_address)
        except blockchain.ChainError:
            balance = None
        result.append({
            "wallet_address": o.wallet_address,
            "name": o.name,
            "sector": o.sector,
            "role": o.role,
            "active": o.active,
            "token_balance": balance,
        })
    return jsonify(result)
