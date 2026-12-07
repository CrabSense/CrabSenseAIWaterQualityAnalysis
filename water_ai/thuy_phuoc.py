"""Versioned owner photo transcriptions, not an equilibrium or toxicity model.

The historical module/route name does not establish the new card's brand.
"""
from datetime import datetime, timezone
from .vision import reject

LEGACY_REVISION = "thuy-phuoc-photo-card-v1"
CURRENT_REVISION = "owner-nh4-photo-20261207-v2"
REVISION = CURRENT_REVISION
SOURCE_SHA256 = "f3a2a77371f6b98fcc100b2074ae36e86d78e2d1b3821770c107cd1b1339a36f"
CHART_LEVELS = (0.0, 0.5, 1.0, 3.0, 5.0)
PH_LEVELS = (7.0, 7.5, 8.0, 8.5, 9.0)
ROWS = {
    0.5: ((0.003, 0.009, 0.03, 0.08, 0.18), ("white", "white", "yellow", "yellow", "yellow")),
    1.0: ((0.006, 0.02, 0.05, 0.15, 0.36), ("white", "yellow", "yellow", "yellow", "yellow")),
    # Preserve the visible 0,03 at pH 8.5 as source data, but never return it
    # from lookup: this disputed printed cell needs independent clarification.
    3.0: ((0.01, 0.03, 0.11, 0.03, 0.72), ("white", "yellow", "yellow", "yellow", "red")),
    5.0: ((0.03, 0.09, 0.27, 0.75, 1.80), ("yellow", "yellow", "yellow", "red", "red")),
}
BLOCKED_CELLS = {(3.0, 8.5): "ambiguous_printed_cell"}
# Historical transcription only. Do not silently rewrite old reference data
# or use it for a new lookup after the supplied photograph superseded it.
LEGACY_CHART_LEVELS = (0.0, 0.5, 1.0, 2.0, 3.0, 5.0)
LEGACY_ROWS = {
    0.5: ROWS[0.5],
    1.0: ROWS[1.0],
    1.5: ((0.01, 0.03, 0.11, 0.30, 0.72), ("white", "yellow", "yellow", "yellow", "red")),
    5.0: ROWS[5.0],
}
LABELS = {"white": "Mức độ an toàn", "yellow": "Mức độ nguy hiểm", "red": "Mức độ rất nguy hiểm"}
LEGACY_SOURCE = "User-provided photographs of Thủy Phước NH4/NH3 color card and pH conversion table"


def reference(revision=CURRENT_REVISION):
    if revision not in (LEGACY_REVISION, CURRENT_REVISION):
        reject("reference_revision", "Unsupported photo reference revision")
    legacy = revision == LEGACY_REVISION
    rows = LEGACY_ROWS if legacy else ROWS
    out = {
        "revision": revision,
        "source": LEGACY_SOURCE if legacy else "Owner-provided NH4/NH3 card photograph received 2026-12-07; brand not visible",
        "chart_levels": list(LEGACY_CHART_LEVELS if legacy else CHART_LEVELS),
        "chart_unit_printed": "mg/L", "table_input_label": "NH4+ sau khi so mau",
        "table_output_label": "Gia tri NH3 thuc te", "ph_levels": list(PH_LEVELS),
        "rows": [{"input": k, "nh3_mg_l_printed": list(v[0]), "card_colors": list(v[1])} for k,v in rows.items()],
        "legend": LABELS.copy(), "chart_only_levels": [0.0,2.0,3.0] if legacy else [0.0],
        "table_only_levels": [1.5] if legacy else [], "interpolation": False,
        "measurand_verified": False, "chemical_accuracy_validated": False,
        "crab_toxicity_threshold_validated": False,
    }
    if legacy:
        return {**out, "status": "superseded", "lookup_enabled": False, "superseded_by": CURRENT_REVISION}
    for row in out["rows"]:
        row["lookup_enabled"] = [(row["input"], ph) not in BLOCKED_CELLS for ph in PH_LEVELS]
    return {
        **out, "status": "photo_transcription_only", "kit": None, "kit_identity_verified": False,
        "source_sha256": SOURCE_SHA256, "source_received_on": "2026-12-07",
        "unavailable_cells": [{"input": 3.0, "ph": 8.5, "printed_text": "0,03", "printed_value": 0.03,
                               "reason": "ambiguous_printed_cell"}],
    }


def lookup(req):
    times = [req.sample_at, req.ph_at]
    if req.temperature_at is not None:
        times.append(req.temperature_at)
    if any(t.tzinfo is None or t.utcoffset() is None for t in times):
        reject("sensor_time", "Use timezone-aware timestamps")
    if any(abs((t-req.sample_at).total_seconds()) > req.max_age_seconds for t in times[1:]):
        reject("sensor_time", "Sensor readings not aligned to sampling event")
    if any((t-datetime.now(timezone.utc)).total_seconds() > 60 for t in times):
        reject("sensor_time", "Future timestamps")
    revision = req.reference_revision
    if revision not in (LEGACY_REVISION, CURRENT_REVISION):
        reject("reference_revision", "Unsupported photo reference revision")
    out = {"revision": revision, "method": "printed_table_exact", "sample_id": req.sample_id,
           "media_id": req.media_id, "input": req.value, "input_basis": req.input_basis,
           "ph": req.ph, "sample_at": req.sample_at.isoformat(), "ph_at": req.ph_at.isoformat(),
           "temperature_c": req.temperature_c, "temperature_at": req.temperature_at.isoformat() if req.temperature_at else None,
           "nh3_mg_l_printed": None, "card_color": None, "card_label": None,
           "chemical_accuracy_validated": False, "crab_toxicity_threshold_validated": False,
           "temperature_salinity_corrected": False,
           "note": "Printed reference only; brand, kit measurand and water matrix unverified. Not a treatment recommendation."}
    if revision == LEGACY_REVISION:
        return {**out, "status": "unavailable", "reason": "reference_superseded"}
    reason = None
    if req.input_basis == "chart" and req.value not in CHART_LEVELS:
        reason = "not_a_printed_chart_level"
    elif req.value not in ROWS:
        reason = "no_printed_table_row"
    elif req.ph not in PH_LEVELS:
        reason = "no_exact_ph_column"
    elif (req.value, req.ph) in BLOCKED_CELLS:
        reason = BLOCKED_CELLS[(req.value, req.ph)]
    if reason:
        return {**out, "status": "unavailable", "reason": reason}
    i = PH_LEVELS.index(req.ph)
    vals, colors = ROWS[req.value]
    return {**out, "status": "reference_only", "nh3_mg_l_printed": vals[i],
            "card_color": colors[i], "card_label": LABELS[colors[i]]}
