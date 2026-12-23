from flask import Blueprint, request, jsonify

from models import db, ThreatSubmission, Vote
import blockchain
import reputation

bp = Blueprint("validation", __name__, url_prefix="/api/validation")


@bp.route("/vote/confirm", methods=["POST"])
def confirm_vote():
    """After an org signs+sends CTIValidation.castVote() from its own
    wallet, POST the result here to index it and sync status/reputation.
    The transaction receipt is verified to contain the matching VoteCast
    event; vote counts and finalization are read back from-chain (source of
    truth) rather than trusted from the client."""
    data = request.get_json(silent=True) or {}
    required = ["onchain_submission_id", "voter_address", "approve", "tx_hash"]
    missing = [f for f in required if data.get(f) is None]
    if missing:
        return jsonify({"error": f"Missing fields: {', '.join(missing)}"}), 400
    if not isinstance(data["approve"], bool):
        return jsonify({"error": "approve must be a boolean"}), 400

    try:
        event = blockchain.verify_vote_tx(
            data["tx_hash"],
            data["onchain_submission_id"],
            data["voter_address"],
            data["approve"],
        )
    except blockchain.ChainError as exc:
        return jsonify({"error": str(exc)}), 400

    submission = ThreatSubmission.query.filter_by(onchain_id=event["submission_id"]).first()
    if submission is None:
        return jsonify({"error": "Submission is not indexed yet"}), 404

    already = Vote.query.filter_by(submission_id=submission.id).all()
    if any(v.voter_address.lower() == event["voter"].lower() for v in already):
        return jsonify({"error": "Vote already indexed"}), 409

    vote = Vote(
        submission_id=submission.id,
        voter_address=event["voter"],
        approve=event["approve"],
        tx_hash=event["tx_hash"],
    )
    db.session.add(vote)

    counts = blockchain.get_vote_counts(event["submission_id"])
    if counts["finalized"]:
        onchain = blockchain.get_submission_onchain(event["submission_id"])
        submission.status = onchain["status"]

    db.session.commit()

    if counts["finalized"]:
        reputation.recompute_reputation(submission.submitter_address)

    return jsonify({
        "recorded": True,
        "vote_counts": counts,
        "submission_status": submission.status,
    }), 201


@bp.route("/<int:onchain_submission_id>", methods=["GET"])
def get_vote_status(onchain_submission_id):
    submission = ThreatSubmission.query.filter_by(onchain_id=onchain_submission_id).first_or_404()
    counts = blockchain.get_vote_counts(onchain_submission_id)
    votes = Vote.query.filter_by(submission_id=submission.id).all()
    return jsonify({
        "onchain_id": onchain_submission_id,
        "status": submission.status,
        "vote_counts": counts,
        "votes": [
            {"voter": v.voter_address, "approve": v.approve, "tx_hash": v.tx_hash}
            for v in votes
        ],
    })
