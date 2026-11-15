import base64
import io
from datetime import datetime,timezone,timedelta
from PIL import Image,ImageDraw
from fastapi.testclient import TestClient
import pytest
from water_ai.api import app
from water_ai.calibration import fit,analyze
from water_ai.schemas import CalibrationRequest,AnalyzeRequest
from water_ai.vision import AnalysisError

KEY=b"test-signing-key-not-for-production-123456"
API="test-api-key-not-for-production-123456789"
def photo(v,ident,ref=150,channel=1):
    im=Image.new("RGB",(100,100),(ref,ref,ref))
    rgb=[150,150,150];rgb[channel]=v
    ImageDraw.Draw(im).rectangle((0,0,19,19),fill=tuple(rgb))
    # Distinguish physical images without altering either ROI.
    im.putpixel((99,99),(len(ident)*7%255,ord(ident[-1])%255,1))
    buf=io.BytesIO();im.save(buf,format="PNG")
    return {"image_b64":base64.b64encode(buf.getvalue()).decode(),"media_id":ident,
            "reaction_seconds":300,"salinity_ppt":15}
def request(analyte="NO2",unit="mg/L NO2",kit="Sera"):
    seconds={"NO2":300,"NO3":120,"NH3":600}[analyte]
    def standard(v,c,id):
        return {**photo(v,id),"reaction_seconds":seconds,"concentration":c}
    return {"area_id":"area1","camera_id":"camera1","analyte":analyte,"unit":unit,"kit":kit,
      "kit_revision":"test-fixture-not-chemical-data","reagent_lot":"lot1",
      "protocol":{"width":100,"height":100,"sample":{"x":0,"y":0,"width":20,"height":20},
      "reference":{"x":50,"y":50,"width":20,"height":20},"reaction_seconds":seconds,"tolerance_seconds":20,
      "sample_volume_ml":5,"min_salinity_ppt":10,"max_salinity_ppt":20},
      "standards":[standard(150,0,"standard0"),standard(120,1,"standard1"),standard(90,2,"standard2")],
      "validation":[standard(135,.5,"holdout1")],"max_validation_error":.1,
      "valid_until":(datetime.now(timezone.utc)+timedelta(days=10)).isoformat()}
def sample(c,req,v=105,ident="sample1"):
    return {**photo(v,ident),"reaction_seconds":req["protocol"]["reaction_seconds"],"area_id":"area1","camera_id":"camera1",
        "analyte":req["analyte"],"reagent_lot":"lot1","calibration_token":c["calibration_token"]}

def test_fit_predict_and_rejections():
    req=request();c=fit(CalibrationRequest.model_validate(req),KEY)
    assert c["curve"]["channel"]==1
    d=sample(c,req)
    out=analyze(AnalyzeRequest.model_validate(d),KEY)
    assert out["value"]==pytest.approx(1.5)
    assert out["confidence"] is None
    assert out["unit"]=="mg/L NO2"
    for change,code in [({"camera_id":"wrong"},"calibration_scope"),({"reaction_seconds":0},"reaction_time"),
                        ({"salinity_ppt":30},"salinity"),({"calibration_token":c["calibration_token"]+"x"},"invalid_calibration"),
                        ({**photo(70,"out1")},"out_of_range"),({**photo(105,"light1",ref=180)},"lighting_drift"),
                        ({**photo(105,"clip1",ref=255)},"image_quality"),({"media_id":"standard0"},"duplicate_image")]:
        with pytest.raises(AnalysisError) as exc:analyze(AnalyzeRequest.model_validate({**d,**change}),KEY)
        assert exc.value.code==code
def test_holdout_not_training_and_ammonia_unit():
    req=request();req["validation"][0]["concentration"]=.8
    with pytest.raises(AnalysisError) as exc:fit(CalibrationRequest.model_validate(req),KEY)
    assert exc.value.code=="validation_failed"
    req=request("NH3","mg/L TAN-N","Thủy Phước")
    c=fit(CalibrationRequest.model_validate(req),KEY)
    assert analyze(AnalyzeRequest.model_validate(sample(c,req)),KEY)["unit"]=="mg/L TAN-N"
def test_api_batch_preserves_success_and_auth(monkeypatch):
    monkeypatch.setenv("WATER_AI_API_KEY",API)
    monkeypatch.setenv("WATER_AI_SIGNING_KEY",KEY.decode())
    with TestClient(app) as client:
        assert client.get("/health").status_code==200
        assert client.get("/v1/assays").status_code==401
        headers={"x-ai-key":API}
        samples=[]
        for analyte,unit,kit in [("NO2","mg/L NO2","Sera"),("NO3","mg/L NO3","VASTOCEAN"),("NH3","mg/L NH4","Thủy Phước")]:
            req=request(analyte,unit,kit)
            response=client.post("/v1/calibrations/fit",json=req,headers=headers)
            assert response.status_code==200,response.text
            samples.append(sample(response.json(),req,ident="sample"+analyte))
        samples[1]["reaction_seconds"]=0
        body={"batch_id":"b1","mode":"scheduled","samples":samples}
        response=client.post("/v1/batches/analyze",json=body,headers=headers)
        assert response.status_code==200,response.text
        assert response.json()["status"]=="partial"
        assert [x["status"] for x in response.json()["results"]]==["estimated","rejected","estimated"]
        assert client.post("/v1/batches/analyze",json={**body,"samples":samples[:1]},headers=headers).status_code==422
        assert client.post("/v1/batches/analyze",json={**body,"mode":"manual","samples":samples[:1]},headers=headers).json()["status"]=="completed"
