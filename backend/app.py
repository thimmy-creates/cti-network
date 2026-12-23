from flask import Flask, jsonify
from flask_cors import CORS
from sqlalchemy import inspect, text
import json
import os

from config import Config
from models import db


def _ensure_schema():
    """db.create_all() never alters existing tables (e.g. a hosted Postgres
    database created by an earlier version). Add columns introduced after the
    initial schema with a lightweight ALTER when missing."""
    inspector = inspect(db.engine)
    if "threat_submissions" not in inspector.get_table_names():
        return
    columns = {c["name"] for c in inspector.get_columns("threat_submissions")}
    if "key_ref" not in columns:
        with db.engine.begin() as conn:
            conn.execute(text("ALTER TABLE threat_submissions ADD COLUMN key_ref VARCHAR(64)"))


def create_app():
    app = Flask(__name__)
    app.config.from_object(Config)

    CORS(app, resources={r"/api/*": {"origins": Config.CORS_ORIGINS}})
    db.init_app(app)

    from routes import orgs, submissions, validation, reputation, zkp
    app.register_blueprint(orgs.bp)
    app.register_blueprint(submissions.bp)
    app.register_blueprint(validation.bp)
    app.register_blueprint(reputation.bp)
    app.register_blueprint(zkp.bp)

    @app.route("/api/health")
    def health():
        return jsonify({"status": "ok"})

    @app.route("/api/chain-info")
    def chain_info():
        """Serves deployed contract addresses + ABIs so the frontend can
        talk to the contracts directly via ethers.js/MetaMask, without the
        backend ever touching an org's private key."""
        artifacts_dir = Config.CHAIN_ARTIFACTS_DIR
        deployment_path = os.path.join(artifacts_dir, "deployment.json")
        if not os.path.exists(deployment_path):
            return jsonify({"error": "Contracts not deployed yet. Run npm run deploy:local."}), 503

        with open(deployment_path) as f:
            deployment = json.load(f)

        contracts = {}
        for name, address in deployment["contracts"].items():
            with open(os.path.join(artifacts_dir, f"{name}.json")) as f:
                contracts[name] = {"address": address, "abi": json.load(f)["abi"]}

        return jsonify({"network": deployment["network"], "contracts": contracts})

    with app.app_context():
        db.create_all()
        _ensure_schema()

    return app


app = create_app()

if __name__ == "__main__":
    app.run(
        debug=os.environ.get("FLASK_DEBUG", "0") == "1",
        port=int(os.environ.get("PORT", "5000")),
    )
