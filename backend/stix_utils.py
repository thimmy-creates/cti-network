"""
Formats submitted threat intel as STIX 2.1 objects/bundles so the network
speaks the same data standard other CTI platforms (MISP, OpenCTI, commercial
TAXII feeds) already expect. Supports the handful of SDOs this MVP accepts:
indicator, malware, campaign. Extend STIX_TYPE_BUILDERS to add more.
"""
from datetime import datetime, timezone

from stix2 import Indicator, Malware, Campaign, Bundle


def _format_timestamp(val):
    if not val:
        return None
    if isinstance(val, str):
        val = val.strip()
        # STIX 2.1 timestamp format requires 'Z' for UTC instead of '+00:00'
        if val.endswith("+00:00"):
            return val[:-6] + "Z"
        return val
    if isinstance(val, datetime):
        return val
    return str(val)


def build_stix_object(stix_type: str, fields: dict):
    """fields is the analyst-supplied form data from the submission UI."""
    if stix_type == "indicator":
        kwargs = {
            "name": fields.get("name", "Unnamed indicator"),
            "description": fields.get("description", ""),
            "pattern": fields["pattern"],           # required, e.g. "[file:hashes.MD5 = '...']"
            "pattern_type": "stix",
        }
        valid_from = _format_timestamp(fields.get("valid_from"))
        if valid_from:
            kwargs["valid_from"] = valid_from
        return Indicator(**kwargs)
    if stix_type == "malware":
        return Malware(
            name=fields.get("name", "Unnamed malware"),
            description=fields.get("description", ""),
            is_family=fields.get("is_family", False),
            malware_types=fields.get("malware_types", ["unknown"]),
        )
    if stix_type == "campaign":
        return Campaign(
            name=fields.get("name", "Unnamed campaign"),
            description=fields.get("description", ""),
        )
    raise ValueError(f"Unsupported stix_type: {stix_type}")


def build_bundle(stix_type: str, fields: dict) -> bytes:
    """Returns the serialized STIX 2.1 bundle bytes ready to push to IPFS."""
    obj = build_stix_object(stix_type, fields)
    bundle = Bundle(objects=[obj])
    return bundle.serialize(pretty=True).encode("utf-8")
