"""Transcription of user-provided Thuy Phuoc NH4/NH3 cards, not equilibrium model."""
from datetime import datetime, timezone
from .vision import reject

REVISION = "thuy-phuoc-photo-card-v1"
CHART_LEVELS = (0.0, 0.5, 1.0, 2.0, 3.0, 5.0)
PH_LEVELS = (7.0, 7.5, 8.0, 8.5, 9.0)
# Preserve printed row 1.5 despite discrepancy with chart. Never interpolate.
ROWS = {
    0.5: ((0.003, 0.009, 0.03, 0.08, 0.18), ("white", "white", "yellow", "yellow", "yellow")),
    1.0: ((0.006, 0.02, 0.05, 0.15, 0.36), ("white", "yellow", "yellow", "yellow", "yellow")),
    1.5: ((0.01, 0.03, 0.11, 0.30, 0.72), ("white", "yellow", "yellow", "yellow", "red")),
    5.0: ((0.03, 0.09, 0.27, 0.75, 1.80), ("yellow", "yellow", "yellow", "red", "red")),
}
LABELS = {"white": "Mức độ an toàn", "yellow": "Mức độ nguy hiểm", "red": "Mức độ rất nguy hiểm"}
SOURCE = "User-provided photographs of Thủy Phước NH4/NH3 color card and pH conversion table"
def reference():
    return {
        "revision": REVISION, "source": SOURCE, "chart_levels": list(CHART_LEVELS),
        "chart_unit_printed": "mg/L", "table_input_label": "NH4+ sau khi so mau",
        "table_output_label": "Gia tri NH3 thuc te", "ph_levels": list(PH_LEVELS),
        "rows": [{"input": k, "nh3_mg_l_printed": list(v[0]), "card_colors": list(v[1])} for k,v in ROWS.items()],
        "legend": LABELS.copy(), "chart_only_levels": [0.0,2.0,3.0],
        "table_only_levels": [1.5], "interpolation": False,
        "measurand_verified": False, "chemical_accuracy_validated": False,
        "crab_toxicity_threshold_validated": False,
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
    out = {"revision": REVISION, "method": "printed_table_exact", "sample_id": req.sample_id,
           "media_id": req.media_id, "input": req.value, "input_basis": req.input_basis,
           "ph": req.ph, "sample_at": req.sample_at.isoformat(), "ph_at": req.ph_at.isoformat(),
           "temperature_c": req.temperature_c, "temperature_at": req.temperature_at.isoformat() if req.temperature_at else None,
           "nh3_mg_l_printed": None, "card_color": None, "card_label": None,
           "chemical_accuracy_validated": False, "crab_toxicity_threshold_validated": False,
           "temperature_salinity_corrected": False,
           "note": "Printed reference only; kit measurand, table discrepancy and water matrix unverified. Not a treatment recommendation."}
    reason = None
    if req.input_basis == "chart" and req.value not in CHART_LEVELS:
        reason = "not_a_printed_chart_level"
    elif req.value not in ROWS:
        reason = "no_printed_table_row"
    elif req.ph not in PH_LEVELS:
        reason = "no_exact_ph_column"
    if reason:
        return {**out, "status": "unavailable", "reason": reason}
    i = PH_LEVELS.index(req.ph)
    vals, colors = ROWS[req.value]
    return {**out, "status": "reference_only", "nh3_mg_l_printed": vals[i],
            "card_color": colors[i], "card_label": LABELS[colors[i]]}
