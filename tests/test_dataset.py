from datetime import datetime,timezone
import base64,json
import pytest
from water_ai.dataset import build
from water_ai.model_registry import register
from test_water_ai import request,photo

def test_reviewed_dataset_and_registry(tmp_path):
    req=request();meta={k:req[k] for k in ("analyte","kit","kit_revision","reagent_lot","unit","camera_id","protocol")}
    meta.update(source_url="private://reference",license="internal")
    path=tmp_path/"sample.png";path.write_bytes(base64.b64decode(photo(105,"sample1")["image_b64"]))
    row={"path":"sample.png","media_id":"m1","preparation_id":"p1","split":"train","concentration":1.5,
         "reaction_seconds":300,"salinity_ppt":15,"label_source":"certified_standard","reference_id":"std-1",
         "reviewed_by":"lab","reviewed_at":datetime.now(timezone.utc).isoformat()}
    out=build({"domain":meta,"samples":[row]},tmp_path)
    assert len(out["dataset_sha256"])==64
    (tmp_path/"neg.png").write_bytes(base64.b64decode(photo(40,"neg1")["image_b64"]))
    negative={**row,"path":"neg.png","media_id":"m2","preparation_id":"p2","label_kind":"optical_negative",
        "label_source":"optical_review","defect":"bubbles","reference_id":"opt-1"}
    negative.pop("concentration")
    screened=build({"domain":meta,"samples":[row,negative]},tmp_path)
    assert screened["samples"][1]["defect"]=="bubbles"
    with pytest.raises(ValueError,match="Optical negative"):
        build({"domain":meta,"samples":[{**negative,"concentration":1}]},tmp_path)
    with pytest.raises(ValueError):build({"domain":meta,"samples":[{**row,"label_source":"ai_prediction"}]},tmp_path)
    report=tmp_path/"report.json";report.write_text(json.dumps({"status":"research_only","production_approved":False}))
    assert register(report,tmp_path/"registry")==register(report,tmp_path/"registry")
    report.write_text(json.dumps({"status":"research_only","production_approved":True}))
    with pytest.raises(ValueError):register(report,tmp_path/"registry")
