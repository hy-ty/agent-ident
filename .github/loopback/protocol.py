"""Shared, closed vocabulary for one offline observation."""

import json

from client_config import ROOT, unique_object

MAX_POSTS = 64
MAX_BYTES = 128 * 1024
FAILURES = ("unsafe", "unavailable", "signal_change", "regression", "sdk_mismatch")


def baseline(client):
    raw = (ROOT / "baselines" / f"{client.adapter}.json").read_text()
    spec = json.loads(raw, object_pairs_hook=unique_object)
    if (
        client.version not in spec["versions"]
        or spec["mode"] != client.mode
        or spec["platform"] != client.platform
        or spec["route"] not in client.paths
    ):
        raise ValueError("Unreviewed observation")
    # Expand only explicit version slots. All other fields must match literally.
    return json.loads(raw.replace("{version}", client.version))
