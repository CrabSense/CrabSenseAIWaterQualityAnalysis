# CrabSenseAIWaterQualityAnalysis

> Dịch vụ **AI Decision Support** + **phân tích chất lượng nước** cho CrabSense.

Theo sheet `10_Ghi_chu`: **không gọi module “AI Detection” đơn thuần** — gọi **AI Decision Support**:

> Video + IoT + History + Manual Inspection → Decision → Recommendation (+ Feedback / Dataset)

## Vai trò

| Mục | Nội dung (Excel) |
|-----|------------------|
| Module | MOD-AI (sheet 03_Module) |
| FR | FR-5.1 … FR-5.8, FR-9.6 WQ Report, FR-9.7 AI Accuracy |
| Platform | Python service + gọi API BE |
| Phụ trách | Member 4 (AI) |

## Chức năng AI Decision Support (Excel FR-5)

| FR | Chức năng | Bảng / API |
|----|-----------|------------|
| FR-5.1 | Phân loại trạng thái + confidence: `normal` / `pre_molt` / `molting` / `softshell` | `ai_detection_result` → `POST /api/ai/detections` |
| FR-5.2 | Tự ghi `molting_record` khi molting/softshell | internal + BE |
| FR-5.3 | Hỗ trợ Manual Inspection checklist | `manual_inspection` |
| FR-5.4 | AI Feedback Correct/Wrong → dataset retrain | `ai_feedback`, `ai_dataset_item` |
| FR-5.5 | Decision Engine recommendation: harvest | continue | treat | move | watch | `ai_recommendation` |
| FR-5.6 | Recommendation outcome (accuracy) | PATCH outcome |
| FR-5.7 | Dataset Management (upload/approve/label/export YOLO) | `ai_dataset*` |
| FR-5.8 | Báo cáo AI Accuracy | `v_ai_accuracy`, `v_recommendation_accuracy` |

## Phân tích Water Quality

- Tiêu thụ time-series từ IoT (`sensor_data`, `water_measurement`)
- Báo cáo / anomaly hỗ trợ FR-9.6 Water Quality Report
- Có thể kết hợp ngưỡng `alert_threshold` (engine alert nằm ở BE)

## Input Decision Engine (Excel)

1. **Video** — `video_capture` + detection label/confidence  
2. **IoT snapshot** — temp, pH, DO, salinity, level (`iot_snapshot_json`)  
3. **History** — molting / ops correlation (`operation_log`)  
4. **Manual** — checklist inspection  

Output: `recommended_action` + `confidence` + `reason` → operator act → `outcome` correct/wrong.

## API phía BE

- `POST /api/ai/detections`
- `POST /api/ai/feedback`, `/api/ai/recommendations`, `/api/ai/datasets`…
- `GET /api/reports/ai-accuracy`, `/api/reports/water-quality`
- Nguồn video: `POST/GET /api/videos`

## Stack đề xuất

- Python 3.11+ (FastAPI / batch worker)
- YOLO (hoặc model phân loại lột) + export dataset
- Client HTTP tới CrabSenseBE
- (Tuỳ chọn) notebook phân tích WQ / accuracy

## Liên kết

- **Edge:** kết quả WQ/AI local đẩy vào [CrabSenseKiosk](https://github.com/CrabSense/CrabSenseKiosk) để đóng gói HDF5 + sync BE
- Video capture mobile: [CrabSenseApp](https://github.com/CrabSense/CrabSenseApp)
- API / DB: [CrabSenseBE](https://github.com/CrabSense/CrabSenseBE)
- IoT data: [CrabSenseIot](https://github.com/CrabSense/CrabSenseIot)
- Review UI: [CrabSenseFE](https://github.com/CrabSense/CrabSenseFE)
