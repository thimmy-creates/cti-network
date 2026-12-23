"""
Reputation engine using the Wilson score interval (lower bound).

Why Wilson instead of a raw approve/total ratio: a contributor with 1/1
validated submissions and one with 99/100 shouldn't rank the same - the
first has almost no evidence behind it. The Wilson lower bound shrinks
scores toward 0.5 when the sample size is small, so it naturally rewards
contributors with a longer track record of accurate submissions and
resists gaming via a couple of lucky early validations.
"""
import math

from models import db, ThreatSubmission, ReputationSnapshot

Z_95 = 1.96  # z-score for 95% confidence


def wilson_lower_bound(positive: int, total: int, z: float = Z_95) -> float:
    if total == 0:
        return 0.0
    phat = positive / total
    denominator = 1 + z ** 2 / total
    centre = phat + z ** 2 / (2 * total)
    margin = z * math.sqrt((phat * (1 - phat) + z ** 2 / (4 * total)) / total)
    return max(0.0, (centre - margin) / denominator)


def recompute_reputation(wallet_address: str) -> ReputationSnapshot:
    validated = ThreatSubmission.query.filter_by(
        submitter_address=wallet_address, status="VALIDATED"
    ).count()
    rejected = ThreatSubmission.query.filter_by(
        submitter_address=wallet_address, status="REJECTED"
    ).count()
    total = validated + rejected

    score = wilson_lower_bound(validated, total)

    snapshot = ReputationSnapshot.query.filter_by(wallet_address=wallet_address).first()
    if snapshot is None:
        snapshot = ReputationSnapshot(wallet_address=wallet_address)
        db.session.add(snapshot)

    snapshot.validated_count = validated
    snapshot.rejected_count = rejected
    snapshot.wilson_score = round(score, 4)
    db.session.commit()
    return snapshot


def leaderboard(limit: int = 20):
    return (
        ReputationSnapshot.query.order_by(ReputationSnapshot.wilson_score.desc())
        .limit(limit)
        .all()
    )
