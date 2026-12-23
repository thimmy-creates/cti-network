from flask import Flask

from models import db, ThreatSubmission
import reputation


def _make_app():
    app = Flask(__name__)
    app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///:memory:"
    app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
    db.init_app(app)
    return app


def _submission(onchain_id, submitter, status):
    return ThreatSubmission(
        onchain_id=onchain_id,
        submitter_address=submitter,
        ipfs_cid=f"cid-{onchain_id}",
        content_hash="0x" + "1" * 64,
        stix_type="indicator",
        status=status,
    )


def test_wilson_lower_bound_edges():
    assert reputation.wilson_lower_bound(0, 0) == 0.0
    assert reputation.wilson_lower_bound(0, 5) == 0.0
    assert 0.0 <= reputation.wilson_lower_bound(3, 5) <= 1.0
    assert reputation.wilson_lower_bound(5, 5) > 0.5


def test_small_sample_does_not_outrank_track_record():
    lucky_first_try = reputation.wilson_lower_bound(1, 1)
    proven_record = reputation.wilson_lower_bound(99, 100)
    assert lucky_first_try < 0.5
    assert proven_record > lucky_first_try


def test_recompute_reputation_and_leaderboard():
    app = _make_app()
    with app.app_context():
        db.create_all()
        db.session.add_all([
            _submission(1, "0xAAA", "VALIDATED"),
            _submission(2, "0xAAA", "VALIDATED"),
            _submission(3, "0xAAA", "REJECTED"),
            _submission(4, "0xBBB", "VALIDATED"),
            _submission(5, "0xBBB", "PENDING"),
        ])
        db.session.commit()

        snap_a = reputation.recompute_reputation("0xAAA")
        assert snap_a.validated_count == 2
        assert snap_a.rejected_count == 1
        assert snap_a.wilson_score == round(reputation.wilson_lower_bound(2, 3), 4)

        snap_b = reputation.recompute_reputation("0xBBB")
        assert snap_b.validated_count == 1
        assert snap_b.rejected_count == 0

        # Recomputing updates the same snapshot row rather than duplicating it.
        db.session.add(_submission(6, "0xBBB", "REJECTED"))
        db.session.commit()
        snap_b2 = reputation.recompute_reputation("0xBBB")
        assert snap_b2.validated_count == 1
        assert snap_b2.rejected_count == 1

        board = reputation.leaderboard()
        assert board[0].wallet_address == "0xAAA"
        assert board[1].wallet_address == "0xBBB"
