"""Data-fitted monotonic calibration, independent holdout and signed artifact."""
import base64
import hashlib
import hmac
import json
from datetime import datetime,timezone,timedelta
import numpy as np
from .schemas import CalibrationRequest, AnalyzeRequest, Protocol
from .vision import extract,lighting,reject

VERSION="rgb-median-monotonic-v1"
GEOMETRY_VERSION="rgb-median-monotonic-v2-qc"
SUPPORTED={VERSION,GEOMETRY_VERSION}
KITS={"NO2":"Sera","NO3":"VASTOCEAN","NH3":"Thủy Phước"}
UNITS={"NO2":{"mg/L NO2"},"NO3":{"mg/L NO3"},"NH3":{"mg/L NH3","mg/L NH4","mg/L TAN-N"}}

def canonical(obj):
    return json.dumps(obj,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False).encode()

def sign(artifact,key):
    raw=canonical(artifact)
    return base64.urlsafe_b64encode(raw).decode()+"."+hmac.new(key,raw,hashlib.sha256).hexdigest()

def verify(token,key):
    try:
        payload,sig=token.split(".")
        raw=base64.b64decode(payload,altchars=b"-_",validate=True)
        if not hmac.compare_digest(sig,hmac.new(key,raw,hashlib.sha256).hexdigest()):
            reject("invalid_calibration","Calibration signature mismatch")
        data=json.loads(raw)
        if data["algorithm"] not in SUPPORTED:
            reject("invalid_calibration","Unsupported calibration version")
        if datetime.fromisoformat(data["valid_until"])<=datetime.now(timezone.utc):
            reject("expired_calibration","Calibration expired")
        return data
    except (ValueError,KeyError,TypeError) as e:
        from .vision import AnalysisError
        if isinstance(e,AnalysisError):raise
        reject("invalid_calibration","Malformed calibration artifact")

def predict(curve,reading):
    feature=reading["ratios"][curve["channel"]]
    x=np.asarray(curve["features"]);y=np.asarray(curve["concentrations"])
    if feature<x[0] or feature>x[-1]:
        reject("out_of_range","Outside calibrated color range; no extrapolation")
    return float(np.interp(feature,x,y))

def fit(req: CalibrationRequest,key: bytes):
    if req.kit.casefold()!=KITS[req.analyte].casefold() or req.unit not in UNITS[req.analyte]:
        reject("kit_unit","Kit or measured unit mismatch")
    now=datetime.now(timezone.utc)
    if req.valid_until.tzinfo is None or not now<req.valid_until<=now+timedelta(days=90):
        reject("validity","Calibration requires UTC-aware expiry within 90 days")
    photos=req.standards+req.validation
    if len({p.media_id for p in photos})!=len(photos):
        reject("duplicate_media","Standard and holdout media must be distinct")
    readings=[extract(p,req.protocol) for p in photos]
    if len({x["sha256"] for x in readings})!=len(readings):
        reject("duplicate_image","Standard and holdout images must be distinct")
    geometry_template=None
    algorithm=VERSION
    if req.protocol.geometry_policy is not None:
        from .geometry import make_template,require_geometry
        geometry_template=make_template(req.standards[0],req.protocol)
        for photo,reading in zip(photos,readings):
            reading["geometry"]=require_geometry(photo,req.protocol,geometry_template)
        algorithm=GEOMETRY_VERSION
    training=readings[:len(req.standards)]
    for item in readings: lighting(training[0],item)
    levels=sorted(set(x.concentration for x in req.standards))
    if len(levels)<3 or levels[0]!=0:
        reject("standard_levels","Need at least three distinct levels including blank")
    if req.max_validation_error>0.1*(levels[-1]-levels[0]):
        reject("validation_tolerance","Validation tolerance exceeds 10% of range")
    # Select channel using training only; holdout must independently pass.
    groups=[[reading["ratios"] for photo,reading in zip(req.standards,training) if photo.concentration==v] for v in levels]
    center=np.asarray([np.median(group,axis=0) for group in groups])
    candidates=[]
    for channel in range(3):
        values=center[:,channel]
        dif=np.diff(values)
        if not (np.all(dif>=.005) or np.all(dif<=-.005)):continue
        gap=float(np.min(np.abs(dif)))
        scatter=max(float(np.max(np.abs(np.asarray(g)[:,channel]-v))) for g,v in zip(groups,values))
        if scatter>gap*.25:continue
        candidates.append((gap/(.005+scatter),channel,values))
    if not candidates:reject("curve_quality","No separable monotonic RGB channel; repeat calibration")
    _,channel,features=max(candidates,key=lambda x:x[0])
    order=np.argsort(features)
    curve={"channel":channel,"features":features[order].tolist(),"concentrations":np.asarray(levels)[order].tolist()}
    checks=[]
    for photo,reading in zip(req.validation,readings[len(req.standards):]):
        if not levels[0]<photo.concentration<levels[-1] or photo.concentration in levels:
            reject("holdout_level","Independent validation must lie between training levels")
        value=predict(curve,reading);error=abs(value-photo.concentration)
        if error>req.max_validation_error:reject("validation_failed","Independent holdout error exceeds tolerance")
        checks.append({"media_id":photo.media_id,"expected":photo.concentration,"estimated":value,"absolute_error":error})
    artifact={"algorithm":algorithm,"area_id":req.area_id,"camera_id":req.camera_id,"analyte":req.analyte,
        "unit":req.unit,"kit":req.kit,"kit_revision":req.kit_revision,"reagent_lot":req.reagent_lot,
        "protocol":req.protocol.model_dump(),"geometry_template":geometry_template,"curve":curve,"baseline":training[0],
        "standard_media":[{"media_id":p.media_id,"concentration":p.concentration,"sha256":rd["sha256"]} for p,rd in zip(req.standards,training)],
        "validation":checks,"excluded_hashes":[x["sha256"] for x in readings],
        "excluded_media_ids":[p.media_id for p in photos],"valid_until":req.valid_until.astimezone(timezone.utc).isoformat(),
        "created_at":now.isoformat(),"max_validation_error":req.max_validation_error}
    return {"calibration_token":sign(artifact,key),"calibration_id":hashlib.sha256(canonical(artifact)).hexdigest(),
            "algorithm":algorithm,"unit":req.unit,"curve":curve,"validation":checks,"valid_until":artifact["valid_until"]}
def inspect_calibration(req: AnalyzeRequest,key: bytes):
    data=verify(req.calibration_token,key)
    for name in ("area_id","camera_id","analyte","reagent_lot"):
        if getattr(req,name)!=data[name]:reject("calibration_scope","Calibration scope or lot mismatch")
    protocol=Protocol.model_validate(data["protocol"])
    reading=extract(req,protocol)
    if data["algorithm"]==GEOMETRY_VERSION:
        from .geometry import require_geometry
        reading["geometry"]=require_geometry(req,protocol,data.get("geometry_template"))
    if reading["sha256"] in data["excluded_hashes"] or req.media_id in data["excluded_media_ids"]:
        reject("duplicate_image","Cannot reuse calibration or validation image")
    lighting(data["baseline"],reading)
    return data,reading

def analyze(req: AnalyzeRequest,key: bytes):
    data,reading=inspect_calibration(req,key)
    value=predict(data["curve"],reading)
    return {"status":"estimated","analyte":req.analyte,"value":round(value,4),"unit":data["unit"],
            "media_id":req.media_id,"algorithm":data["algorithm"],"calibration_id":hashlib.sha256(canonical(data)).hexdigest(),
            "evidence":reading,"holdout_max_error":max(x["absolute_error"] for x in data["validation"]),
            "confidence":None,"note":"Calibrated optical estimate; holdout error is not a confidence interval."}
