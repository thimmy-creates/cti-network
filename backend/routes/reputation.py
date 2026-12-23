from flask import Blueprint, jsonify

import reputation as reputation_engine
from models import ReputationSnapshot
import blockchain

bp = Blueprint("reputation", __name__, url_prefix="/api/reputation")


@bp.route("/<address>", methods=["GET"])
def get_reputation(address):
    snapshot = ReputationSnapshot.query.filter_by(wallet_address=address).first()
    if snapshot is None:
        snapshot = reputation_engine.recompute_reputation(address)
    return jsonify({
        "wallet_address": address,
        "wilson_score": snapshot.wilson_score,
        "validated_count": snapshot.validated_count,
        "rejected_count": snapshot.rejected_count,
        "token_balance": blockchain.token_balance(address),
    })


@bp.route("/leaderboard", methods=["GET"])
def get_leaderboard():
    rows = reputation_engine.leaderboard()
    return jsonify([
        {
            "wallet_address": r.wallet_address,
            "wilson_score": r.wilson_score,
            "validated_count": r.validated_count,
            "rejected_count": r.rejected_count,
        }
        for r in rows
    ])
