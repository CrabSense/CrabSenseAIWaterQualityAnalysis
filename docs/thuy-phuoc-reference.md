# Owner-supplied NH4/NH3 photo-card reference

## Current photograph

Revision `owner-nh4-photo-20261207-v2` transcribes the NH4/NH3 card photograph supplied by the project owner on 2026-12-07. Its SHA-256 is `f3a2a77371f6b98fcc100b2074ae36e86d78e2d1b3821770c107cd1b1339a36f`. The photograph is identified by its digest, not copied into this repository. No manufacturer name is visible on this card: metadata returns `kit: null` and `kit_identity_verified: false`. The historical module and URL names containing `thuy-phuoc` remain for API compatibility and do not establish the brand of this photograph.

The color scale prints mg/L with levels **0, 0.5, 1, 3, 5**. The table labels its input **NH4+ after color matching** and output **actual NH3**. Its rows are **0.5, 1, 3, 5**, with pH columns **7, 7.5, 8, 8.5, 9**. Printed labels are source evidence, not an independent verification of the kit measurand, water matrix or chemical accuracy.

| NH4 row | pH 7 | pH 7.5 | pH 8 | pH 8.5 | pH 9 |
| --- | --- | --- | --- | --- | --- |
| 0.5 | 0.003 | 0.009 | 0.03 | 0.08 | 0.18 |
| 1 | 0.006 | 0.02 | 0.05 | 0.15 | 0.36 |
| 3 | 0.01 | 0.03 | 0.11 | **Unavailable; photograph prints `0,03`** | 0.72 |
| 5 | 0.03 | 0.09 | 0.27 | 0.75 | 1.80 |

The disputed row 3 / pH 8.5 cell is preserved as printed data (`printed_text: "0,03"`, `printed_value: 0.03`) in reference metadata. Its row has a parallel `lookup_enabled` array with `false` for that cell, and `unavailable_cells` explains the reason. A lookup returns `status: "unavailable"`, `reason: "ambiguous_printed_cell"`, and null result/color/label. It never returns 0.03, substitutes 0.30, or estimates a replacement. Independent clarification is required before enabling this cell. The other 19 exact cells are reference-only transcriptions. The chart's zero level has no table row; no zero result is assumed.

## Versioned API and rollout

Authenticated `GET /v1/ammonia/thuy-phuoc/reference` returns v2 by default. The `revision` query parameter accepts `owner-nh4-photo-20261207-v2` or `thuy-phuoc-photo-card-v1`. Unknown revisions are rejected. Reference responses identify the source, printed unit/labels, chart levels, rows, legend and unavailable cells; they are not calibrated optical models.

Authenticated `POST /v1/ammonia/thuy-phuoc/lookup` accepts:

- `reference_revision`: explicitly use `owner-nh4-photo-20261207-v2` for a new lookup.
- `sample_id`, `media_id`, `value`, `input_basis` (`chart` or explicit `table_row`), `ph`, `sample_at`, `ph_at`.
- Optional paired `temperature_c` / `temperature_at` and `max_age_seconds` (default 10).

Timezone-aware, aligned observations remain required. The response echoes the selected revision, identity, input and timestamps. Exact supported cells return `reference_only`. Missing chart levels, rows or exact pH columns return `unavailable` with a null result and a reason. Both input bases block the disputed cell. There is no interpolation, rounding to the nearest pH or concentration, or invented row. `table_row` is an explicit manual lookup, not a color classifier. Temperature is recorded only; `temperature_salinity_corrected` remains false.

Missing `reference_revision` defaults to the legacy revision. Missing or explicit v1 requests return `unavailable`, `reference_superseded`, null result/color/label and the **v1** revision echo. They never silently switch to v2. This retains a response that older BE clients can validate while preventing new calculations from the superseded transcription. Deploy this AI support before a BE client sends explicit v2; the BE client must validate the exact revision it requested.

## Historical reference

`GET /v1/ammonia/thuy-phuoc/reference?revision=thuy-phuoc-photo-card-v1` preserves the old transcription: chart 0/0.5/1/2/3/5, table rows 0.5/1/1.5/5, and the historical row 1.5 / pH 8.5 value 0.30. It is marked `superseded`, `lookup_enabled: false`, and points to v2. These values describe the previous record, not the newly supplied photograph. Existing stored v1 assessments and their hashes must remain unchanged; retrieve the stored snapshot rather than recomputing historical results with v2.

## Interpretation boundaries

Table colors retain the printed legend; they are not validated crab toxicity thresholds. Brand, kit measurand, chemical accuracy, applicability to the water matrix and toxicity thresholds remain unverified. Do not automatically feed continuous optical estimates or rounded pH to this endpoint. There is no RGB calibration from this phone photograph: use actual standards, controlled optics, lot-specific signed calibration and independent validation. `/v1/ammonia/convert` remains separate and requires explicit units, temperature, salinity and aligned timestamps. This change does not alter assay chemistry, firmware timings, equilibrium calculations, dosing or treatment decisions.
