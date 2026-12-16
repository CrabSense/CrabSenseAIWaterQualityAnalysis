import base64,io
from PIL import Image
import numpy as np
import pytest
from fastapi.testclient import TestClient
from water_ai.calibration import fit,analyze,GEOMETRY_VERSION,VERSION
from water_ai.schemas import CalibrationRequest,AnalyzeRequest
from water_ai.vision import AnalysisError
from water_ai.api import app
from test_water_ai import request,sample,KEY,API

PATTERN=np.random.default_rng(7).integers(20,230,(16,16,3),dtype=np.uint8)
def anchor(photo,shift=0,missing=False):
    photo=dict(photo)
    with Image.open(io.BytesIO(base64.b64decode(photo["image_b64"]))) as im:
        im=im.convert("RGB")
        if not missing:im.paste(Image.fromarray(PATTERN),(25+shift,50))
        buf=io.BytesIO();im.save(buf,format="PNG")
    photo["image_b64"]=base64.b64encode(buf.getvalue()).decode()
    return photo
def setup():
    req=request()
    req["protocol"]["geometry_policy"]={"anchor":{"x":25,"y":50,"width":16,"height":16}}
    for key in ("standards","validation"):req[key]=[anchor(p) for p in req[key]]
    c=fit(CalibrationRequest.model_validate(req),KEY)
    return req,c
def test_geometry_is_enforced_on_fit_and_every_inference():
    req,c=setup()
    assert c["algorithm"]==GEOMETRY_VERSION
    good=anchor(sample(c,req))
    out=analyze(AnalyzeRequest.model_validate(good),KEY)
    assert out["value"]==pytest.approx(1.5)
    assert out["evidence"]["geometry"]["status"]=="aligned"
    for bad,code in [(anchor(sample(c,req),2),"camera_shift"),(anchor(sample(c,req),missing=True),"anchor_mismatch")]:
        with pytest.raises(AnalysisError) as exc:analyze(AnalyzeRequest.model_validate(bad),KEY)
        assert exc.value.code==code
    req["validation"][0]=anchor(sample(c,req,135,"newval"),2)
    req["validation"][0].pop("area_id");req["validation"][0].pop("camera_id")
    for name in ("analyte","reagent_lot","calibration_token"):req["validation"][0].pop(name)
    req["validation"][0]["concentration"]=.5
    with pytest.raises(AnalysisError):fit(CalibrationRequest.model_validate(req),KEY)
def test_legacy_and_policy(monkeypatch):
    legacy=request();c=fit(CalibrationRequest.model_validate(legacy),KEY)
    assert analyze(AnalyzeRequest.model_validate(sample(c,legacy)),KEY)["algorithm"]==VERSION
    monkeypatch.setenv("WATER_AI_API_KEY",API);monkeypatch.setenv("WATER_AI_SIGNING_KEY",KEY.decode())
    monkeypatch.setenv("WATER_AI_REQUIRE_GEOMETRY","1")
    with TestClient(app) as client:
        assert client.post("/v1/calibrations/fit",json=legacy,headers={"x-ai-key":API}).status_code==422
        monkeypatch.setenv("WATER_AI_REQUIRE_GEOMETRY","invalid")
        assert client.post("/v1/calibrations/fit",json=legacy,headers={"x-ai-key":API}).status_code==503
        monkeypatch.setenv("WATER_AI_REQUIRE_GEOMETRY","1")
        req,_=setup()
        assert client.post("/v1/calibrations/fit",json=req,headers={"x-ai-key":API}).status_code==200

def test_signed_inspection_and_batch_gate(monkeypatch):
    req,c=setup()
    good=anchor(sample(c,req));bad=anchor(sample(c,req),2)
    monkeypatch.setenv("WATER_AI_API_KEY",API);monkeypatch.setenv("WATER_AI_SIGNING_KEY",KEY.decode())
    headers={"x-ai-key":API}
    with TestClient(app) as client:
        result=client.post("/v1/calibrations/inspect",json=good,headers=headers)
        assert result.status_code==200,result.text
        assert result.json()["geometry_required"] is True
        assert client.post("/v1/calibrations/inspect",json=bad,headers=headers).status_code==422
        out=client.post("/v1/batches/analyze",json={"batch_id":"batch","mode":"manual","samples":[bad]},headers=headers)
        assert out.json()["status"]=="failed"
        assert out.json()["results"][0]["error"]=="camera_shift"
        out=client.post("/v1/calibrations/validate",json={"sample":bad,"expected":1.5,"max_error":.1},headers=headers)
        assert out.status_code==422

def test_geometry_focus_loss_and_missing_anchor_are_rejected():
    req,c=setup()
    good=anchor(sample(c,req))
    # Reduce local contrast without changing either optical ROI or anchor position.
    # Correlation remains high but Laplacian variance falls below signed focus ratio.
    bad=dict(good)
    with Image.open(io.BytesIO(base64.b64decode(good["image_b64"]))) as im:
        im=im.convert("RGB")
        faded=(128+(PATTERN.astype(np.float32)-128)*.5).astype(np.uint8)
        im.paste(Image.fromarray(faded),(25,50))
        buf=io.BytesIO();im.save(buf,format="PNG")
    bad["image_b64"]=base64.b64encode(buf.getvalue()).decode()
    with pytest.raises(AnalysisError) as exc:
        analyze(AnalyzeRequest.model_validate(bad),KEY)
    assert exc.value.code=="focus"
    with pytest.raises(AnalysisError) as exc:
        analyze(AnalyzeRequest.model_validate(anchor(sample(c,req),missing=True)),KEY)
    assert exc.value.code=="anchor_mismatch"
    evidence=analyze(AnalyzeRequest.model_validate(good),KEY)["evidence"]["geometry"]
    assert evidence["shift_px"]==[0,0]
    assert evidence["vial_identity_verified"] is False
    assert evidence["liquid_level_verified"] is False
