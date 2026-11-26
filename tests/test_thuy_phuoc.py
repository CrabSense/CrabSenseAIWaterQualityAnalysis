from datetime import datetime, timezone, timedelta
import pytest
from fastapi.testclient import TestClient
from water_ai.api import app
from water_ai.schemas import ThuyPhuocLookupRequest
from water_ai.thuy_phuoc import lookup, reference, ROWS, PH_LEVELS
from water_ai.vision import AnalysisError

def data(**updates):
    now=datetime.now(timezone.utc).isoformat()
    return {"sample_id":"sample-1","media_id":"photo-1","value":0.5,"input_basis":"chart","ph":7.0,
            "sample_at":now,"ph_at":now,**updates}
def get(**updates):
    return lookup(ThuyPhuocLookupRequest.model_validate(data(**updates)))
def test_reference_literal():
    r=reference()
    assert r["chart_levels"]==[0,0.5,1,2,3,5]
    assert r["ph_levels"]==[7,7.5,8,8.5,9]
    assert r["table_only_levels"]==[1.5] and r["chart_only_levels"]==[0,2,3]
    expected=[[.003,.009,.03,.08,.18],[.006,.02,.05,.15,.36],[.01,.03,.11,.30,.72],[.03,.09,.27,.75,1.8]]
    colors=[["white","white","yellow","yellow","yellow"],["white","yellow","yellow","yellow","yellow"],
            ["white","yellow","yellow","yellow","red"],["yellow","yellow","yellow","red","red"]]
    for i,row in enumerate(r["rows"]):
        assert row["nh3_mg_l_printed"]==expected[i]
        assert row["card_colors"]==colors[i]
        for j,ph in enumerate(PH_LEVELS):
            x=get(value=row["input"],ph=ph,input_basis="table_row")
            assert x["status"]=="reference_only" and x["nh3_mg_l_printed"]==expected[i][j]
            assert x["card_color"]==colors[i][j] and not x["crab_toxicity_threshold_validated"]
def test_missing_not_interpolated():
    for value in (0,2,3,1.5,10,0.7):
        x=get(value=value)
        assert x["status"]=="unavailable" and x["nh3_mg_l_printed"] is None
    for ph in (6.9,7.1,8.25,9.1):
        assert get(ph=ph)["status"]=="unavailable"
    assert get(value=1.5,input_basis="table_row")["nh3_mg_l_printed"]==.01
def test_alignment():
    with pytest.raises(AnalysisError) as e:
        get(ph_at=(datetime.now(timezone.utc)-timedelta(seconds=30)).isoformat())
    assert e.value.code=="sensor_time"
    with pytest.raises(AnalysisError):
        get(ph_at="2026-01-01T00:00:00")
def test_routes(monkeypatch):
    api="test-api-key-not-for-production-123456789"
    monkeypatch.setenv("WATER_AI_API_KEY",api)
    monkeypatch.setenv("WATER_AI_SIGNING_KEY","test-signing-key-not-for-production-123456")
    with TestClient(app) as client:
        base="/v1/ammonia/thuy-phuoc"
        assert client.get(base+"/reference").status_code==401
        headers={"x-ai-key":api}
        assert client.get(base+"/reference",headers=headers).json()["chart_levels"]==[0,.5,1,2,3,5]
        assert client.post(base+"/lookup",headers=headers,json=data(value=5,ph=9)).json()["nh3_mg_l_printed"]==1.8
        assert client.post(base+"/lookup",headers=headers,json=data(value=3)).json()["status"]=="unavailable"
        assert client.post(base+"/lookup",headers=headers,json=data(temperature_c=25)).status_code==422
