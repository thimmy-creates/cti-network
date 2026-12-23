import json

import pytest

import stix_utils


def test_build_indicator_bundle():
    raw = stix_utils.build_bundle(
        "indicator",
        {
            "name": "Malicious C2 IP",
            "description": "Observed beaconing",
            "pattern": "[ipv4-addr:value = '203.0.113.10']",
        },
    )
    bundle = json.loads(raw)
    assert bundle["type"] == "bundle"
    obj = bundle["objects"][0]
    assert obj["type"] == "indicator"
    assert obj["name"] == "Malicious C2 IP"
    assert obj["pattern"] == "[ipv4-addr:value = '203.0.113.10']"
    assert obj["pattern_type"] == "stix"


def test_build_malware_and_campaign_bundles():
    malware = json.loads(stix_utils.build_bundle("malware", {"name": "LoaderX"}))["objects"][0]
    assert malware["type"] == "malware"
    assert malware["name"] == "LoaderX"

    campaign = json.loads(stix_utils.build_bundle("campaign", {"name": "OpExample"}))["objects"][0]
    assert campaign["type"] == "campaign"
    assert campaign["name"] == "OpExample"


def test_unsupported_type_raises():
    with pytest.raises(ValueError):
        stix_utils.build_bundle("identity", {})


def test_indicator_requires_pattern():
    with pytest.raises(KeyError):
        stix_utils.build_bundle("indicator", {"name": "No pattern"})
