# CrabSenseAIWaterQualityAnalysis

Dịch vụ AI đo màu nước độc lập của CrabSense. Python/FastAPI; không phải firmware hay hệ thống nhận diện cua. Mã nhận diện cua thuộc repo ai-molting-crabs. Các chức năng decision support tổng hợp video, IoT và history trong README ban đầu là định hướng dài hạn, chưa được triển khai trong service này.

## Phạm vi v1
- NO2 Sera, NO3 VASTOCEAN, NH3/NH4 Thủy Phước.
- Computer vision: JPEG/PNG, ROI mẫu và ROI tham chiếu, median RGB, kiểm tra ánh sáng, độ đồng nhất, clipping, hướng ảnh và độ mặn/thời gian.
- Học đường hiệu chuẩn từ ít nhất 3 nồng độ khác nhau gồm mẫu trắng 0; hỗ trợ ảnh lặp. Chọn kênh RGB bằng tập train, kiểm tra mẫu đối chứng độc lập, nội suy đơn điệu; không ngoại suy hoặc tạo confidence giả.
- API phân tích 1 mẫu hoặc batch 1–3 mẫu; lịch định kỳ yêu cầu đủ 3 chất và xử lý ảnh đồng thời. Lỗi từng mẫu không làm mất kết quả khác.
- Artifact hiệu chuẩn ký HMAC-SHA256, pin khu, camera, loại kit, revision, lô, đơn vị và ngày hết hạn. Không có DB riêng: BE sở hữu lịch, ảnh, quyền truy cập, thu hồi calibration, phiên đo và kết quả. AI không gửi lệnh bơm/van và không tự động tính NH3 từ NH4/TAN.

## Chạy local
Python 3.12:
```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
export WATER_AI_API_KEY="$(python -c 'import secrets;print(secrets.token_hex(32))')"
export WATER_AI_SIGNING_KEY="$(python -c 'import secrets;print(secrets.token_hex(32))')"
uvicorn water_ai.api:app --host 127.0.0.1 --port 8080
# Terminal khác:
python -m pytest -q
```
Docker: docker build -t crabsense-water-ai . ; docker run --rm --env-file .env -p 127.0.0.1:8080:8080 crabsense-water-ai. Set both keys independently; use a secret manager in production. Keep signing key stable across restarts; rotation invalidates old tokens. Only BE or trusted edge should call service over private network/TLS. Do not expose directly to browser or public internet. Service authenticates machine, not end-user/farm authorization. Limit reverse proxy body to 40 MiB and enforce request timeouts. One service instance has a two-request processing gate, batch up to three parallel image operations.

## API
All endpoints except GET /health require header X-AI-Key. JSON uses snake_case; no arbitrary remote image URLs.
| Method | Path | Purpose |
|---|---|---|
| GET | /health | Service credentials/config ready; not a chemical readiness check |
| GET | /v1/assays | Kit references, Sera chart levels, known unknowns |
| POST | /v1/calibrations/fit | Fit signed calibration from standards and independent validation |
| POST | /v1/analyze | Estimate one sample using signed artifact |
| POST | /v1/batches/analyze | Analyze 1–3 samples; scheduled requires exactly all three |

OpenAPI: /docs. Example exact payloads: tests/test_water_ai.py. Each photo: image_b64 (raw image encoded Base64), media_id, reaction_seconds, salinity_ppt; standards also concentration. Calibration: area_id, camera_id, analyte, unit, kit, kit_revision, reagent_lot, protocol, standards, validation, max_validation_error, valid_until (timezone-aware <=90 days). Protocol: image width/height, sample/reference ROI x/y/width/height, reaction_seconds, tolerance_seconds, sample_volume_ml, salinity range. Inference: photo + area_id, camera_id, analyte, reagent_lot, calibration_token. Batch: batch_id, mode, samples (full inference requests). Single rejects with 422 error code; batch returns completed/partial/failed and per-sample status. 40 MiB total JSON / 5 MiB decoded per photo / 8 MP maximum, so compress standards accordingly. No image is stored in the AI process.

## BE integration (next task; not wired yet)
CrabSenseBE downloads authorized private media from storage, calls fit, and saves returned calibration_token, calibration_id, algorithm, curve, validation, kit revision and expiry with its calibration record. BE checks revocation and farm/camera/media ownership before every inference request. Pass image bytes, not a public URL. Persist returned value/unit/evidence, algorithm, calibration ID and job/batch/source IDs in WaterAnalysisRuns. No automatic persistence inside AI; BE is responsible for idempotency, duplicate sample detection across runs, capture timing and audit. Existing C# estimator must be explicitly replaced or version-routed after integration; do not mix V1 C# curves with this service. No changes to BE in this commit.

## Laboratory acceptance before operational use
Sera chart values are manufacturer reference levels, not RGB calibration. VASTOCEAN and Thủy Phước numeric chart/units still need verified instructions; no invented values. Fit from actual known-concentration solutions in the physical chamber, same kit/lot/temperature/salinity, fixed camera exposure/white balance and stable LED/reference patch. Select correct measured unit (mg/L NO2, mg/L NO3, mg/L NH3, mg/L NH4 or mg/L TAN-N); only free NH3 is NH3. Test repeatability, interference, detection/quantitation limits and comparison to reference lab method; set acceptance criteria before treatment decisions. Independent validation error is not statistical uncertainty or proof of chemical accuracy. Synthetic test PNGs verify software only. No trained CNN weights, dataset or physical hardware validation included. Training here means fitting monotonic calibration, not deep learning.

## Work areas
vision.py = image processing; calibration.py = model fit/inference; api.py/schemas.py = contract; tests + Docker + GitHub Actions = QA. All code changes consolidated in one feature commit.

## Quality/monitoring and offline training
- POST /v1/images/inspect: photo + protocol; returns RGB/HSV/Lab/optical-density proxy and ROI diagnostics. Optional anchor_photo + anchor_roi with textured fixed-chamber fiducial detects shift/focus relative to reference; not actual liquid-level, vial identity or bubble classification. V1 inference is unchanged and does not enforce optional anchor check. BE should call inspection and enforce approved QC before production use.
- POST /v1/calibrations/validate: {sample: AnalyzeRequest, expected, max_error}; independent control check; BE persists pass/fail and revokes/blocks calibration on failure. AI has no DB.
- POST /v1/analyze/replicates: {samples:[AnalyzeRequest,...],max_range,replicate_kind}; returns mean, SD, observed range, pass/fail; no statistical confidence interval.
- POST /v1/ammonia/convert: explicit verified measurand and pH/temp/salinity timestamps; conservative saltwater Whitfield regression domain, not a toxicity threshold or automatic conversion of an unknown kit. BE must obtain contemporaneous calibrated sensors and verify measured unit before use.
- GET /ready: service readiness only. GET /v1/models and /metrics (authenticated): supported algorithm and bounded process-level counters/latency sums. No auto model deployment or rollback; v1 pinned calibration remains served. Offline candidates must be validated and approved before a future versioned inference release.
- [Dataset registry and training](docs/datasets.md): source links, exact-kit manifest, grouped train/validation/test, compares monotonic, Ridge and PLS regression. Synthetic fixture test exercises actual training, not chemical accuracy. No downloaded exact-kit dataset or production weights. Independent BE integration of new endpoints, QC storage, alerts and model registry is a separate change.

## Geometry-gated calibration (v2)
Protocol accepts optional geometry_policy: {anchor:{x,y,width,height},max_shift:4,min_correlation:0.92,min_focus_ratio:0.5}. Use a textured physical fiducial fixed to the holder, 16–64 px per side, separate from both color ROIs including search margin. The service stores a compact signed template from the first standard, checks every training/validation frame, and enforces geometry, lighting and optical QC on every inference and control check. A shifted/obscured anchor or poor focus rejects the image. It does NOT certify vial identity, fill level, bubbles, or actual chemical timing. No automatic ROI translation. Legacy v1 tokens still work; set WATER_AI_REQUIRE_GEOMETRY=1 to require v2 for new fits. POST /v1/calibrations/inspect accepts AnalyzeRequest and checks the signed calibration without estimating concentration; not a substitute for the mandatory analyze gate. /v1/models lists both supported versions. Request admission times out after 5 seconds (503 + Retry-After); no durable queue. /metrics adds process CPU seconds and peak resident memory, not host telemetry.

## Native dataset and model research
Run python -m water_ai.dataset reviewed.json --output manifest.json (same directory). Input has domain (existing training metadata and protocol) and samples (existing manifest rows plus label_source=certified_standard/reference_lab, reference_id, reviewed_by, reviewed_at with timezone, optional sha256). Rejects prediction-as-label, duplicate images, and preparation leakage; outputs content hashes. Then run python -m water_ai.training manifest.json --output data/report.json. Register immutable research report by python -m water_ai.model_registry data/report.json --registry data/registry. This local catalog deliberately does not promote or deploy candidates. Existing inference remains signed monotonic v1/v2; promotion of a concentration model requires exact-kit lab data and BE approval workflow. Research GitHub workflow now also trains a compact CNN heatmap keypoint model on the public GITW data, with validation selection and held-out test report/weights SHA256. It remains research only and is not shipped in the service image. No exact-kit concentration training or physical acceptance has been performed.

## Supplied NH4 printed-card reference
Authenticated GET /v1/ammonia/thuy-phuoc/reference and POST /v1/ammonia/thuy-phuoc/lookup retain their existing paths. The current photo reference is `owner-nh4-photo-20261207-v2`: five color levels, 19 readable lookup cells and one disputed cell that returns unavailable. The brand is not visible in the supplied card photograph. Legacy v1 metadata remains readable; new lookups of the superseded transcription return unavailable. Existing persisted results are not rewritten. No RGB calibration is taken from product or phone photographs. Lookup remains reference-only, never interpolation or a toxicity decision, and does not replace the separate equilibrium endpoint. See [reference contract](docs/thuy-phuoc-reference.md) and [the supplied kit cards](docs/wf04-supplied-kit-cards.md).
