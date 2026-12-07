from datetime import datetime, timezone, timedelta
import pytest
from fastapi.testclient import TestClient
from water_ai.api import app
from water_ai.schemas import ThuyPhuocLookupRequest
from water_ai.thuy_phuoc import lookup, reference, CURRENT_REVISION, LEGACY_REVISION
from water_ai.vision import AnalysisError

def data(**updates):
    now=datetime.now(timezone.utc).isoformat()
    return {"reference_revision":CURRENT_REVISION,"sample_id":"sample-1","media_id":"photo-1","value":0.5,"input_basis":"chart","ph":7.0,
            "sample_at":now,"ph_at":now,**updates}
def get(**updates):
    return lookup(ThuyPhuocLookupRequest.model_validate(data(**updates)))
def test_current_reference_matches_supplied_photo_and_identifies_blocked_cell():
    r=reference()
    assert r["revision"]==CURRENT_REVISION
    assert r["kit"] is None and not r["kit_identity_verified"]
    assert r["source_received_on"]=="2026-12-07"
    assert r["source_sha256"]=="f3a2a77371f6b98fcc100b2074ae36e86d78e2d1b3821770c107cd1b1339a36f"
    assert r["chart_levels"]==[0,0.5,1,3,5]
    assert r["ph_levels"]==[7,7.5,8,8.5,9]
    assert r["table_only_levels"]==[] and r["chart_only_levels"]==[0]
    assert [row["input"] for row in r["rows"]]==[.5,1,3,5]
    expected=[[.003,.009,.03,.08,.18],[.006,.02,.05,.15,.36],[.01,.03,.11,.03,.72],[.03,.09,.27,.75,1.8]]
    colors=[["white","white","yellow","yellow","yellow"],["white","yellow","yellow","yellow","yellow"],
            ["white","yellow","yellow","yellow","red"],["yellow","yellow","yellow","red","red"]]
    for i,row in enumerate(r["rows"]):
        assert row["nh3_mg_l_printed"]==expected[i]
        assert row["card_colors"]==colors[i]
        assert row["lookup_enabled"]==([True,True,True,False,True] if row["input"]==3 else [True]*5)
    assert r["unavailable_cells"]==[{"input":3,"ph":8.5,"printed_text":"0,03","printed_value":.03,
                                      "reason":"ambiguous_printed_cell"}]
    assert not r["measurand_verified"] and not r["chemical_accuracy_validated"]
    assert not r["crab_toxicity_threshold_validated"] and not r["interpolation"]


# Expected numbers are independently transcribed from the supplied photograph;
# the disputed cell intentionally has no usable numeric expectation.
@pytest.mark.parametrize("value,expected",[
    (.5,[.003,.009,.03,.08,.18]),
    (1,[.006,.02,.05,.15,.36]),
    (3,[.01,.03,.11,None,.72]),
    (5,[.03,.09,.27,.75,1.8]),
])
@pytest.mark.parametrize("column,ph",enumerate([7,7.5,8,8.5,9]))
def test_exact_v2_chart_cells(value,expected,column,ph):
    x=get(value=value,ph=ph)
    assert x["revision"]==CURRENT_REVISION and x["input"]==value and x["ph"]==ph
    assert not x["chemical_accuracy_validated"] and not x["crab_toxicity_threshold_validated"]
    assert not x["temperature_salinity_corrected"]
    if expected[column] is None:
        assert x["status"]=="unavailable" and x["reason"]=="ambiguous_printed_cell"
        assert x["nh3_mg_l_printed"] is None and x["card_color"] is None and x["card_label"] is None
    else:
        assert x["status"]=="reference_only" and x["nh3_mg_l_printed"]==expected[column]


def test_explicit_table_row_cannot_bypass_ambiguous_cell():
    x=get(value=3,ph=8.5,input_basis="table_row")
    assert x["status"]=="unavailable" and x["reason"]=="ambiguous_printed_cell"
    assert x["nh3_mg_l_printed"] is None and x["card_color"] is None and x["card_label"] is None


def test_legacy_metadata_is_preserved_without_enabling_new_lookups():
    r=reference(LEGACY_REVISION)
    assert r["revision"]==LEGACY_REVISION
    assert r["chart_levels"]==[0,.5,1,2,3,5]
    assert r["table_only_levels"]==[1.5] and r["chart_only_levels"]==[0,2,3]
    assert [row["input"] for row in r["rows"]]==[.5,1,1.5,5]
    assert r["rows"][2]["nh3_mg_l_printed"]==[.01,.03,.11,.30,.72]
    assert r["status"]=="superseded" and not r["lookup_enabled"]
    assert r["superseded_by"]==CURRENT_REVISION


@pytest.mark.parametrize("explicit",[False,True])
def test_legacy_clients_receive_compatible_unavailable_response(explicit):
    payload=data(value=1.5,ph=8.5,input_basis="table_row")
    if explicit:payload["reference_revision"]=LEGACY_REVISION
    else:payload.pop("reference_revision")
    x=lookup(ThuyPhuocLookupRequest.model_validate(payload))
    assert x["revision"]==LEGACY_REVISION and x["method"]=="printed_table_exact"
    assert x["status"]=="unavailable" and x["reason"]=="reference_superseded"
    assert x["nh3_mg_l_printed"] is None and x["card_color"] is None and x["card_label"] is None
    assert x["sample_id"]==payload["sample_id"] and x["media_id"]==payload["media_id"]
    assert x["sample_at"]==payload["sample_at"] and x["ph_at"]==payload["ph_at"]


def test_missing_not_interpolated():
    for value in (0,2,1.5,10,0.7,2.999):
        x=get(value=value)
        assert x["status"]=="unavailable" and x["nh3_mg_l_printed"] is None
    for ph in (6.9,7.1,8.25,9.1):
        assert get(ph=ph)["status"]=="unavailable"
    assert get(value=1.5,input_basis="table_row")["reason"]=="no_printed_table_row"


@pytest.mark.parametrize("revision",[CURRENT_REVISION,LEGACY_REVISION])
def test_alignment(revision):
    with pytest.raises(AnalysisError) as e:
        get(reference_revision=revision,ph_at=(datetime.now(timezone.utc)-timedelta(seconds=30)).isoformat())
    assert e.value.code=="sensor_time"
    with pytest.raises(AnalysisError):
        get(reference_revision=revision,ph_at="2026-01-01T00:00:00")


def test_routes(monkeypatch):
    api="test-api-key-not-for-production-123456789"
    monkeypatch.setenv("WATER_AI_API_KEY",api)
    monkeypatch.setenv("WATER_AI_SIGNING_KEY","test-signing-key-not-for-production-123456")
    with TestClient(app) as client:
        base="/v1/ammonia/thuy-phuoc"
        assert client.get(base+"/reference").status_code==401
        assert client.post(base+"/lookup",json=data()).status_code==401
        headers={"x-ai-key":api}
        current=client.get(base+"/reference",headers=headers).json()
        assert current["revision"]==CURRENT_REVISION and current["chart_levels"]==[0,.5,1,3,5]
        old=client.get(base+"/reference",headers=headers,params={"revision":LEGACY_REVISION}).json()
        assert old["revision"]==LEGACY_REVISION and old["chart_levels"]==[0,.5,1,2,3,5]
        assert client.post(base+"/lookup",headers=headers,json=data(value=5,ph=9)).json()["nh3_mg_l_printed"]==1.8
        assert client.post(base+"/lookup",headers=headers,json=data(value=3,ph=7)).json()["nh3_mg_l_printed"]==.01
        blocked=client.post(base+"/lookup",headers=headers,json=data(value=3,ph=8.5)).json()
        assert blocked["revision"]==CURRENT_REVISION and blocked["reason"]=="ambiguous_printed_cell"
        assert blocked["status"]=="unavailable" and blocked["nh3_mg_l_printed"] is None
        legacy=data();legacy.pop("reference_revision")
        unchanged=client.post(base+"/lookup",headers=headers,json=legacy)
        assert unchanged.status_code==200 and unchanged.json()["revision"]==LEGACY_REVISION
        assert unchanged.json()["reason"]=="reference_superseded" and unchanged.json()["nh3_mg_l_printed"] is None
        for revision in ("unknown",CURRENT_REVISION.upper(),""):
            assert client.get(base+"/reference",headers=headers,params={"revision":revision}).status_code==422
            assert client.post(base+"/lookup",headers=headers,json=data(reference_revision=revision)).status_code==422
        assert client.post(base+"/lookup",headers=headers,json=data(temperature_c=25)).status_code==422
