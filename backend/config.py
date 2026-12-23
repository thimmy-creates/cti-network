import os
from dotenv import load_dotenv

load_dotenv()

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


class Config:
    _db_url = os.environ.get("DATABASE_URL") or f"sqlite:///{os.path.join(BASE_DIR, 'cti_index.db')}"
    if _db_url.startswith("postgresql://"):
        _db_url = _db_url.replace("postgresql://", "postgresql+pg8000://", 1)
    SQLALCHEMY_DATABASE_URI = _db_url
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    # Web3 / chain connection. Must point at the same chain the contracts in
    # backend/chain_artifacts/deployment.json were deployed to.
    WEB3_PROVIDER_URI = os.environ.get("WEB3_PROVIDER_URI", "http://127.0.0.1:8545")
    CHAIN_ARTIFACTS_DIR = os.path.join(BASE_DIR, "chain_artifacts")

    # Account the backend uses to relay transactions on behalf of orgs that
    # don't run their own node (they sign with their own wallet client-side
    # in production; this account is only used for admin/seed scripts).
    BACKEND_PRIVATE_KEY = os.environ.get("BACKEND_PRIVATE_KEY")

    # IPFS pinning via Pinata
    PINATA_JWT = os.environ.get("PINATA_JWT")
    IPFS_GATEWAY_URL = os.environ.get("IPFS_GATEWAY_URL", "https://gateway.pinata.cloud/ipfs/")

    # Master secret: unlocks the persisted key vault and derives per-attribute
    # encryption secrets. Override in production and keep it out of git.
    SECRET_KEY = os.environ.get("SECRET_KEY", "dev-secret-change-me")

    # Encrypted-at-rest key vault (wrapped attribute keys). Defaults to a file
    # next to the backend so keys survive restarts.
    KEY_VAULT_PATH = os.environ.get("KEY_VAULT_PATH") or os.path.join(BASE_DIR, "key_vault.json")

    # Comma-separated list of frontend origins allowed to call the API.
    # "null" allows pages opened straight from disk (file://), whose Origin
    # header is literally `null`. Serving the frontend over HTTP is still the
    # recommended setup.
    CORS_ORIGINS = [
        origin.strip()
        for origin in os.environ.get(
            "CORS_ORIGINS", "http://127.0.0.1:8000,http://localhost:8000,null"
        ).split(",")
        if origin.strip()
    ]
