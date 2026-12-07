"""Right-side wiring hypotheses relative to the Nov 7 B map. Python 3.8+."""
import csv
from itertools import product
from pathlib import Path

STAGES = ("pad_fpc", "feedthrough", "fpc_zap", "zap", "adapter", "samidare")
# Right-side CT1..8 in the B installation model.
CT_TO_CI = (1, 3, 5, 7, 2, 4, 6, 8)
BASE = Path(__file__).with_name("pad_to_SAMIDARE_GET_model_B.csv")


def load_map(path=BASE):
    with open(path, encoding="utf-8-sig", newline="") as handle:
        rows = sorted(csv.DictReader(handle), key=lambda r: int(r["pad_id"]))
    if [int(r["pad_id"]) for r in rows] != list(range(4048)):
        raise ValueError("Expected exactly pad IDs 0..4047")
    return rows


def endpoint(row, flips):
    """DAQ endpoint predicted for this physical pad under the six switches."""
    cable1, feed, cable2, zap, adapter, sam = flips
    ci = int(row["zap_input_connector"][2:])
    pin = int(row["zap_input_pin"])
    if cable1:
        pin = 35 - pin
    if feed:
        # In-plane half turn of the 2 x 4 array, including lane order.
        ct = CT_TO_CI.index(ci)
        ci = CT_TO_CI[7 - ct]
        pin = 35 - pin
    if cable2:
        pin = 35 - pin
    if zap:
        # Mirror both CI group and within-group signal contacts.
        ci, pin = 9 - ci, 35 - pin
    cn = (ci + 1) // 2
    p = 2 * pin + 6 if ci % 2 else 75 - 2 * pin
    j = 5 - cn if adapter else cn  # flip four input positions, mate same pin
    output = "J5" if j <= 2 else "J6"
    q = p - 2 if j % 2 else p + 62
    r = q if sam else 141 - q
    chip, channel = divmod(r - 7, 32)
    return row["unit_id"], output, chip, channel


def candidates(rows):
    """Yield (six-bit label, gather indices, B pad IDs unavailable in candidate).

    indices[new_pad] is the old B pad whose hit to draw here, or None.
    """
    off = (False,) * 6
    right = rows[2024:]
    by_key = {}
    for row in right:
        key = (row["unit_id"], row["SLOT2"], int(row["chip"]), int(row["channel"]))
        if endpoint(row, off) != key or key in by_key:
            raise ValueError("Expected unique Nov 7 model B endpoints")
        by_key[key] = int(row["pad_id"])
    for bits in product((0, 1), repeat=6):
        keys = [endpoint(row, bits) for row in right]
        if len(set(keys)) != len(keys):
            raise ValueError("Candidate endpoint collision")
        indices = list(range(2024)) + [by_key.get(k) for k in keys]
        missing = sorted(set(by_key.values()).difference(indices))
        yield "".join(map(str, bits)), indices, missing


def remap(hits, indices, fill=0):
    """Return 4048 values, retaining the value type at every mapped pad."""
    if len(hits) != 4048 or len(indices) != 4048:
        raise ValueError("Expected 4048 items indexed by pad_id")
    return [fill if source is None else hits[source] for source in indices]

