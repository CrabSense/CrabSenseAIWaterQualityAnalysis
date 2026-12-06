from datetime import datetime,timezone,timedelta
import base64,json
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from water_ai.api import app
from water_ai.training import train_manifest
from test_water_ai import request,sample,photo,KEY,API
from water_ai.calibration import fit
from water_ai.schemas import CalibrationRequest

def test_new_apis(monkeypatch):
    monkeypatch.setenv("WATER_AI_API_KEY",API);monkeypatch.setenv("WATER_AI_SIGNING_KEY",KEY.decode())
    req=request();c=fit(CalibrationRequest.model_validate(req),KEY)
    headers={"x-ai-key":API}
    with TestClient(app) as client:
        assert client.get("/ready").status_code==200
        assert client.get("/metrics").status_code==401
        assert client.get("/v1/models",headers=headers).status_code==200
        out=client.post("/v1/images/inspect",json={"photo":photo(105,"inspect1"),"protocol":req["protocol"]},headers=headers)
        assert out.status_code==200,out.text
        assert out.json()["vial_identity_verified"] is False
        assert len(out.json()["features"]["lab"])==3
        p=sample(c,req)
        out=client.post("/v1/calibrations/validate",json={"sample":p,"expected":1.5,"max_error":.1},headers=headers)
        assert out.status_code==200,out.text
        assert out.json()["status"]=="passed"
        out=client.post("/v1/calibrations/validate",json={"sample":p,"expected":1.0,"max_error":.1},headers=headers)
        assert out.json()["status"]=="failed"
        out=client.post("/v1/analyze/replicates",json={"samples":[p,sample(c,req,104,"sample2")],
            "max_range":.1,"replicate_kind":"independent_preparations"},headers=headers)
        assert out.status_code==200,out.text
        assert out.json()["status"]=="passed"
        t=datetime.now(timezone.utc).isoformat()
        body={"value":1,"unit":"mg/L TAN-N","ph":8.2,"temperature_c":23.8,"salinity_ppt":10,
            "sample_at":t,"ph_at":t,"temperature_at":t,"salinity_at":t}
        out=client.post("/v1/ammonia/convert",json=body,headers=headers)
        assert out.status_code==200,out.text
        assert out.json()["unionized_fraction"]==pytest.approx(.0731945055,abs=1e-8)  # literal 298 K in EPA equation
        body["ph_at"]=(datetime.now(timezone.utc)-timedelta(hours=2)).isoformat()
        assert client.post("/v1/ammonia/convert",json=body,headers=headers).status_code==422
        assert client.get("/metrics",headers=headers).json()["requests"]

def test_offline_training_and_leakage(tmp_path):
    m={"analyte":"NO2","kit":"Sera","unit":"mg/L NO2","kit_revision":"fixture","reagent_lot":"fixture",
       "camera_id":"fixture","source_kind":"synthetic_fixture","source_url":"local-test","license":"test-only",
       "protocol":request()["protocol"],"samples":[]}
    # 9 independent fixture files; never mistaken for measured water.
    for i,split in enumerate(("train","validation","test")):
        for j,(v,c) in enumerate(((150,0),(120,1),(90,2))):
            ident=f"fixture{i}{j}{i}"
            p=photo(v,ident);path=tmp_path/(ident+".png")
            path.write_bytes(base64.b64decode(p["image_b64"]))
            m["samples"].append({"path":path.name,"media_id":ident,"preparation_id":ident,"split":split,
                "concentration":c,"reaction_seconds":300,"salinity_ppt":15})
    out=train_manifest(m,tmp_path)
    assert out["production_approved"] is False
    assert out["optical_negatives"]["n"]==0
    assert out["test"]["monotonic"]["metrics"]["mae"]<1e-8
    glare=photo(40,"glare1");(tmp_path/"glare1.png").write_bytes(base64.b64decode(glare["image_b64"]))
    held={**m,"samples":[*m["samples"],{"path":"glare1.png","media_id":"glare1","preparation_id":"glare1","split":"train",
        "label_kind":"optical_negative","defect":"glare","reaction_seconds":300,"salinity_ppt":15}]}
    screened=train_manifest(held,tmp_path)
    assert screened["counts"]=={"train":3,"validation":3,"test":3}
    assert screened["optical_negatives"]["by_defect"]=={"glare":1}
    held["samples"][-1]["concentration"]=0
    with pytest.raises(ValueError,match="Optical negative"):train_manifest(held,tmp_path)
    ammonia={**m,"analyte":"NH3","kit":"Thủy Phước","unit":"mg/L NH3"}
    with pytest.raises(ValueError,match="measurand"):train_manifest(ammonia,tmp_path)
    m["samples"][-1]["preparation_id"]=m["samples"][0]["preparation_id"]
    with pytest.raises(ValueError,match="leakage"):train_manifest(m,tmp_path)


def test_anchor_shift_and_focus():
    import io
    import numpy as np
    from PIL import Image
    from water_ai.geometry import inspect_anchor
    from water_ai.schemas import Protocol,Photo,Roi
    from water_ai.vision import AnalysisError
    protocol=Protocol.model_validate(request()["protocol"])
    pattern=np.random.default_rng(42).integers(30,220,(16,16,3),dtype=np.uint8)
    def frame(offset):
        img=Image.new("RGB",(100,100),(150,150,150))
        img.paste(Image.fromarray(pattern),(25+offset,50))
        buf=io.BytesIO();img.save(buf,format="PNG")
        return Photo(image_b64=base64.b64encode(buf.getvalue()).decode(),media_id=str(offset),reaction_seconds=300,salinity_ppt=15)
    roi=Roi(x=25,y=50,width=16,height=16)
    assert inspect_anchor(frame(0),frame(0),protocol,roi)["status"]=="aligned"
    with pytest.raises(AnalysisError) as exc:
        inspect_anchor(frame(2),frame(0),protocol,roi)
    assert exc.value.code=="camera_shift"
