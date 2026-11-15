"""Additional optical diagnostics; fixed ROI is not proof of vial/sample identity."""
import colorsys
import numpy as np
from .vision import extract, lighting, reject
from .calibration import verify, analyze
from .schemas import Protocol

def color_features(reading):
    sample=np.asarray(reading["sample_rgb"],dtype=float)/255
    ref=np.asarray(reading["reference_rgb"],dtype=float)/255
    def linear(x):
        return np.where(x<=.04045,x/12.92,((x+.055)/1.055)**2.4)
    def lab(x):
        xyz=np.array([[.4124564,.3575761,.1804375],[.2126729,.7151522,.0721750],[.0193339,.1191920,.9503041]])@linear(x)
        t=xyz/np.array([.95047,1.,1.08883])
        g=np.where(t>(6/29)**3,np.cbrt(t),t/(3*(6/29)**2)+4/29)
        return np.array([116*g[1]-16,500*(g[0]-g[1]),200*(g[1]-g[2])])
    h,s,v=colorsys.rgb_to_hsv(*sample)
    return {"ratios":(sample/ref).tolist(),"hsv":[h,s,v],"lab":lab(sample).tolist(),
            "lab_delta":(lab(sample)-lab(ref)).tolist(),
            "optical_density_proxy":(-np.log10(np.maximum(linear(sample)/linear(ref),1e-8))).tolist()}

def inspect(photo,protocol):
    reading=extract(photo,protocol)
    return {"status":"optical_roi_pass","evidence":reading,"features":color_features(reading),
            "sample_roi":protocol.sample.model_dump(),"reference_roi":protocol.reference.model_dump(),
            "vial_identity_verified":False,"liquid_level_verified":False,
            "note":"Fixed ROI diagnostics only; no proof of vial presence, fill level or assay identity."}

def check(req,key):
    data=verify(req.sample.calibration_token,key)
    if not min(data["curve"]["concentrations"])<=req.expected<=max(data["curve"]["concentrations"]):
        reject("control_range","Control concentration outside calibrated range")
    if req.max_error>data["max_validation_error"]:
        reject("control_tolerance","Control tolerance exceeds calibration acceptance")
    out=analyze(req.sample,key)
    err=abs(out["value"]-req.expected)
    return {"status":"passed" if err<=req.max_error else "failed","calibration_id":out["calibration_id"],
            "analyte":out["analyte"],"unit":out["unit"],"algorithm":out["algorithm"],"expected":req.expected,"estimated":out["value"],
            "absolute_error":err,"max_error":req.max_error,"media_id":out["media_id"],
            "evidence":out["evidence"],"action":"continue" if err<=req.max_error else "block_and_recalibrate"}

def replicates(req,key):
    first=req.samples[0]
    if any(s.calibration_token!=first.calibration_token or s.area_id!=first.area_id or s.camera_id!=first.camera_id or
           s.analyte!=first.analyte or s.reagent_lot!=first.reagent_lot for s in req.samples):
        reject("replicate_scope","All replicates must use the same calibration and scope")
    results=[analyze(s,key) for s in req.samples]
    if len({r["evidence"]["sha256"] for r in results})!=len(results):
        reject("duplicate_image","Replicates need distinct images")
    values=np.asarray([r["value"] for r in results])
    span=float(np.ptp(values))
    mean=float(np.mean(values))
    return {"status":"passed" if span<=req.max_range else "failed","mean":mean,"sd":float(np.std(values,ddof=1)),
            "range":span,"unit":results[0]["unit"],"calibration_id":results[0]["calibration_id"],
            "n":len(results),"results":results,"replicate_kind":req.replicate_kind,
            "note":"Observed repeatability only, not a confidence interval or analytical uncertainty."}
