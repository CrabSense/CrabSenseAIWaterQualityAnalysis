# Dataset registry and acceptance

No public dataset verified for the exact Sera / VASTOCEAN / Thủy Phước liquid assay + CrabSense round vial. Never substitute another assay's color/concentration curve. Sources below are research candidates, not downloaded training data or production weights.

| Source | Data and access | Use / restriction |
|---|---|---|
| [Dryad: Luka et al. 2017](https://doi.org/10.5061/dryad.pj475) | downloadable XLSX, nitrite Griess saturation and spectrometer measurements; [file figure 8](https://datadryad.org/downloads/file_stream/43183) | external numeric benchmark only, not raw vial images or Sera calibration |
| [TUM nitrate whitepaper](https://mediatum.ub.tum.de/doc/1783558/document.pdf) | 231 images and extracted feature table described; Merck MQuant strips, multiple cameras; dataset download not confirmed | research on illumination/ROI, not VASTOCEAN |
| [Roman et al. 2026](https://doi.org/10.1007/s10661-026-15297-y) | 1938 nitrate + 1190 nitrite Hach strip images; available on request | ask authors for data/license; do not assume public download |
| [Nguyen Quoc et al. 2026](https://doi.org/10.1016/j.aca.2026.345097) | 5400 NO2/NH4 images, 6 smartphones; download/license not confirmed | research candidate; verify assay and rights |
| [Dryad: Zhang et al. 2023](https://doi.org/10.5061/dryad.z8w9ghxg9) | downloadable colorimetry experiment images/code; other analytes | general reference/lighting methods only |

## Geometry / liquid-level research datasets
- [GITW repackaged dataset](https://huggingface.co/datasets/tlpss/gitw-256x256): 1,000 annotated 256x256 transparent drinking-glass crops, CC BY 4.0, original DOI [10.5281/zenodo.17288503](https://doi.org/10.5281/zenodo.17288503). Public labeled fluid-level point; not chemistry. Research workflow fits a lightweight keypoint ridge baseline using published train/val/test splits, reports held-out pixel errors against a mean baseline, publishes JSON artifact (no auto-deployment). Check performance on actual round CrabSense vials before adopting.
- [DTLD](https://github.com/dualtransparency/TCLD): 27,458 biomedical liquid-level images; verify download/license and adapt to actual station.
- [LabPics](https://doi.org/10.5281/zenodo.4736111): vessel/liquid/foam masks, academic use only per dataset documentation; permission required for other usage. Not automatically downloaded or redistributed.

The Dryad NO2 XLSX download attempted in CI returned HTTP 403. The inspection script is available for a locally obtained, permitted workbook, but no external nitrite numeric model has been fitted. External sources do not establish a valid concentration model for CrabSense.

## Native data acquisition

One manifest per analyte, kit revision, reagent lot, camera, optical geometry, unit and sample matrix. Capture blank and at least 5–8 levels spanning verified kit range, with >=3 independently prepared samples per level on multiple days (more near operational decision levels). Capture separate validation/test preparations; never split frames of one preparation across train/validation/test. Keep raw images and metadata, source/license, temperature, salinity, reagent timing, camera settings, lab standard concentration and traceability. Hold out entire acquisition days/lots/cameras for robustness experiments. Include empty/misaligned vial, bubbles, dirty glass, glare and defocus as separately labeled negative images, not concentration labels. For NH3 verify measured quantity and units. A color chart PDF is not a photo dataset.

## Training

`python -m water_ai.training path/to/manifest.json --output data/research-report.json`

Manifest schema: analyte, kit, kit_revision, reagent_lot, unit, camera_id, protocol (existing API shape), source_kind (crabsense_measured / research_other_chemistry / synthetic_fixture), source_url, license, samples (path relative to manifest, media_id, preparation_id, split train/validation/test, reaction_seconds, salinity_ppt). Concentration samples carry concentration. Optical negatives set label_kind=optical_negative and defect to empty_vial, misaligned, bubbles, dirty_glass, glare, or defocus, and must not carry concentration; they are counted separately and never fit the curve. An NH3 manifest must set measurand_verified=true for mg/L NH3, mg/L NH4, or mg/L TAN-N. Raw photos must be JPEG/PNG and meet the protocol. Training computes RGB ratios, HSV, Lab delta, optical density proxy; compares training-fitted monotonic baseline Ridge and PLS with validation-only hyperparameter/model selection. Independent test metrics include MAE/RMSE/bias/max error and coverage. Rejects duplicate hashes and group leakage. No external download is automated; check licenses before acquiring data. No production promotion from this CLI; production v1 still requires its signed per-camera calibration and independent holdout. No physical dataset or weights checked in.

LOD/LOQ and uncertainty require method-specific replicated blanks and low-concentration samples, verified analytical reference and interferences. Do not infer from synthetic fixtures or holdout error alone. Record repeatability and independent reference comparisons in BE; do not claim a validated detection limit until lab acceptance.
