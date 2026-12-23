from datetime import datetime
from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()


class Organization(db.Model):
    """Off-chain mirror of CTIRegistry, kept in sync via chain events so the
    dashboard can query without hitting the node on every page load."""
    __tablename__ = "organizations"

    id = db.Column(db.Integer, primary_key=True)
    wallet_address = db.Column(db.String(42), unique=True, nullable=False, index=True)
    name = db.Column(db.String(255), nullable=False)
    sector = db.Column(db.String(100))          # used to derive ABE attribute tags
    role = db.Column(db.String(20), default="ANALYST")
    active = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class ThreatSubmission(db.Model):
    """Off-chain index of CTIThreatIntel submissions, keyed by the on-chain
    submission id. The IPFS CID + content hash are the source of truth for
    integrity; this row is a fast-lookup cache plus STIX metadata."""
    __tablename__ = "threat_submissions"

    id = db.Column(db.Integer, primary_key=True)
    onchain_id = db.Column(db.Integer, unique=True, nullable=False, index=True)
    submitter_address = db.Column(db.String(42), nullable=False, index=True)
    ipfs_cid = db.Column(db.String(100), nullable=False)
    content_hash = db.Column(db.String(66), nullable=False)  # 0x + 64 hex chars
    stix_type = db.Column(db.String(50))
    tx_hash = db.Column(db.String(66))
    status = db.Column(db.String(20), default="PENDING")  # PENDING / VALIDATED / REJECTED
    access_attribute = db.Column(db.String(100))  # ABE policy tag, e.g. "sector:Banking"
    key_ref = db.Column(db.String(64))  # lookup ref into the KeyVault for encrypted payloads
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    votes = db.relationship("Vote", backref="submission", lazy=True)


class Vote(db.Model):
    """Mirror of CTIValidation vote events - the authoritative vote count is
    on-chain; this lets reputation.py compute Wilson scores without re-reading
    the whole chain on every request."""
    __tablename__ = "votes"

    id = db.Column(db.Integer, primary_key=True)
    submission_id = db.Column(db.Integer, db.ForeignKey("threat_submissions.id"), nullable=False)
    voter_address = db.Column(db.String(42), nullable=False, index=True)
    approve = db.Column(db.Boolean, nullable=False)
    tx_hash = db.Column(db.String(66))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class ReputationSnapshot(db.Model):
    """Latest computed Wilson-score reputation per organization. Recomputed
    whenever a submission this org made gets validated/rejected."""
    __tablename__ = "reputation_snapshots"

    id = db.Column(db.Integer, primary_key=True)
    wallet_address = db.Column(db.String(42), unique=True, nullable=False, index=True)
    validated_count = db.Column(db.Integer, default=0)
    rejected_count = db.Column(db.Integer, default=0)
    wilson_score = db.Column(db.Float, default=0.0)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
