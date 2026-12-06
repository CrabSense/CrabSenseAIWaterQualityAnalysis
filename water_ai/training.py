"""Offline research training: grouped split, separate chemistry, no automatic promotion."""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import numpy as np
from .quality import color_features
from .vision import extract, AnalysisError
from .schemas import Protocol, Photo
from .calibration import KITS, UNITS
from .dataset import DEFECTS

FEATURE_VERSION="rgb-hsv-lab-od-v1"
def features(reading):
    f=color_features(reading)
    return np.asarray(f["ratios"]+f["hsv"]+f["lab_delta"]+f["optical_density_proxy"],dtype=float)

def report(y,pred):
    err=np.asarray(pred)-np.asarray(y)
    return {"n":len(err),"mae":float(np.mean(abs(err))),"rmse":float(np.sqrt(np.mean(err**2))),
            "bias":float(np.mean(err)),"max_absolute_error":float(np.max(abs(err)))}

def ridge(x,y,alpha):
    mean=x.mean(axis=0);scale=x.std(axis=0);scale[scale<1e-8]=1
    z=(x-mean)/scale
    intercept=float(y.mean())
    coef=np.linalg.solve(z.T@z+alpha*np.eye(z.shape[1]),z.T@(y-intercept))
    return {"mean":mean.tolist(),"scale":scale.tolist(),"coef":coef.tolist(),"intercept":intercept,"alpha":alpha}

def pls(x,y,components):
    # PLS1 NIPALS on training data only.
    mean=x.mean(axis=0);scale=x.std(axis=0);scale[scale<1e-8]=1
    z=(x-mean)/scale;intercept=float(y.mean());v=y-intercept
    weights=[];loads=[];ys=[]
    for _ in range(components):
        w=z.T@v;norm=np.linalg.norm(w)
        if norm<1e-10:break
        w=w/norm;t=z@w;den=t@t
        if den<1e-10:break
        p=z.T@t/den;q=float(v@t/den)
        weights.append(w);loads.append(p);ys.append(q)
        z=z-np.outer(t,p);v=v-t*q
    if not weights:raise ValueError("PLS cannot fit constant data")
    W=np.column_stack(weights);P=np.column_stack(loads)
    coef=W@np.linalg.pinv(P.T@W)@np.asarray(ys)
    return {"mean":mean.tolist(),"scale":scale.tolist(),"coef":coef.tolist(),"intercept":intercept,"components":len(weights)}

def predict(model,x):
    return (x-np.asarray(model["mean"]))/np.asarray(model["scale"])@np.asarray(model["coef"])+model["intercept"]

def train_manifest(manifest,root):
    # Never use sample variants across splits; one manifest represents one optical domain.
    required=("analyte","kit","kit_revision","reagent_lot","unit","camera_id","protocol","source_kind","source_url","license")
    if any(not manifest.get(k) for k in required):raise ValueError("Missing provenance or optical domain")
    if manifest["source_kind"] not in ("crabsense_measured","research_other_chemistry","synthetic_fixture"):
        raise ValueError("Unknown data provenance")
    a=manifest["analyte"]
    if a not in KITS or manifest["unit"] not in UNITS[a]:raise ValueError("Invalid analyte or unit")
    if a=="NH3" and manifest.get("measurand_verified") is not True:
        raise ValueError("NH3 training requires a verified measurand")
    if manifest["source_kind"]=="crabsense_measured" and manifest["kit"].casefold()!=KITS[a].casefold():
        raise ValueError("Wrong kit for CrabSense")
    p=Protocol.model_validate(manifest["protocol"])
    concentrations=[row for row in manifest["samples"] if row.get("label_kind","concentration")=="concentration"]
    if not 9<=len(concentrations)<=5000:raise ValueError("Expected 9–5000 concentration entries")
    groups={}; hashes=set(); ids=set(); splits={k:[] for k in ("train","validation","test")}; negatives=[]
    for row in manifest["samples"]:
        kind=row.get("label_kind","concentration")
        split=row["split"]; group=row["preparation_id"]
        if not group or split not in splits or (group in groups and groups[group]!=split):
            raise ValueError("Preparation leakage or invalid split")
        groups[group]=split
        path=(root/row["path"]).resolve()
        if not path.is_relative_to(root.resolve()) or not path.is_file() or path.stat().st_size>5*1024*1024:
            raise ValueError("Invalid image path/size")
        raw=path.read_bytes()
        photo=Photo(image_b64=base64.b64encode(raw).decode(),media_id=row["media_id"],
                    reaction_seconds=row["reaction_seconds"],salinity_ppt=row["salinity_ppt"])
        if kind=="optical_negative":
            if row.get("defect") not in DEFECTS or "concentration" in row:
                raise ValueError("Optical negative needs a defect and must not carry a concentration")
            try:
                digest=extract(photo,p)["sha256"];outcome="still_accepted"
            except AnalysisError as error:
                digest=hashlib.sha256(raw).hexdigest();outcome=error.code
            if row.get("sha256") not in (None,digest) or digest in hashes or photo.media_id in ids:
                raise ValueError("Duplicate image/media or checksum mismatch")
            hashes.add(digest);ids.add(photo.media_id)
            negatives.append({"defect":row["defect"],"split":split,"outcome":outcome})
            continue
        if kind!="concentration":raise ValueError("Unknown label kind")
        reading=extract(photo,p)
        if row.get("sha256") not in (None,reading["sha256"]):raise ValueError("Manifest image checksum mismatch")
        if reading["sha256"] in hashes or photo.media_id in ids:raise ValueError("Duplicate image/media")
        hashes.add(reading["sha256"]);ids.add(photo.media_id)
        c=float(row["concentration"])
        if not np.isfinite(c) or not 0<=c<=10000:raise ValueError("Invalid label")
        splits[split].append((features(reading),c))
    if any(sum(v==split for v in groups.values())<3 for split in splits) or any(len(v)<3 for v in splits.values()) or any(len({r[1] for r in v})<2 for v in splits.values()):
        raise ValueError("Need >=3 samples and >=2 levels in each independent split")
    def xy(k):
        rows=splits[k];return np.stack([r[0] for r in rows]),np.asarray([r[1] for r in rows])
    x,y=xy("train"); xv,yv=xy("validation");xt,yt=xy("test")
    if len(set(y))<3 or min(y)!=0 or min(yv)<min(y) or max(yv)>max(y) or min(yt)<min(y) or max(yt)>max(y):
        raise ValueError("Train must span >=3 levels including blank; no extrapolation")
    # Baseline: choose a monotonic RGB channel using training only.
    levels=np.unique(y); candidates=[]
    for c in range(3):
        f=np.asarray([np.median(x[y==v,c]) for v in levels])
        d=np.diff(f)
        if np.all(d>=.005) or np.all(d<=-.005):
            order=np.argsort(f); candidates.append((float(np.min(abs(d))),c,f[order],levels[order]))
    if not candidates:raise ValueError("No monotonic baseline")
    _,c,fx,cy=max(candidates,key=lambda v:v[0])
    def baseline(z):
        return np.interp(z[:,c],fx,cy,left=np.nan,right=np.nan)
    # Validation selects candidate; test is untouched until selection.
    models=[ridge(x,y,a) for a in (.01,.1,1.,10.,100.)]
    chosen=min(models,key=lambda m:report(yv,predict(m,xv))["mae"])
    pls_model=min([pls(x,y,i) for i in range(1,min(3,len(y)-1)+1)],key=lambda m:report(yv,predict(m,xv))["mae"])
    bv=baseline(xv);bt=baseline(xt)
    def bounded(y,p):
        ok=np.isfinite(p)
        return {"coverage":float(ok.mean()),"metrics":report(y[ok],p[ok]) if ok.any() else None}
    def range_check(p):
        return np.where((p>=min(y))&(p<=max(y)),p,np.nan)
    rv=range_check(predict(chosen,xv));rt=range_check(predict(chosen,xt))
    bval=bounded(yv,bv);rval=bounded(yv,rv)
    pval=bounded(yv,range_check(predict(pls_model,xv)))
    reports={"monotonic":bval,"ridge":rval,"pls":pval}
    selected=min(reports,key=lambda k:(-reports[k]["coverage"],reports[k]["metrics"]["mae"] if reports[k]["metrics"] else float("inf")))
    return {"status":"research_only","feature_version":FEATURE_VERSION,"source_kind":manifest["source_kind"],
            "domain":{k:manifest[k] for k in required if k!="protocol"},"selected_by_validation":selected,
            "models":{"ridge":chosen,"pls":pls_model,"monotonic":{"channel":c,"features":fx.tolist(),"concentrations":cy.tolist()}},
            "validation":reports,
            "test":{"monotonic":bounded(yt,bt),"ridge":bounded(yt,rt),"pls":bounded(yt,range_check(predict(pls_model,xt)))},
            "counts":{k:len(v) for k,v in splits.items()},
            "optical_negatives":{"n":len(negatives),"still_accepted":sum(x["outcome"]=="still_accepted" for x in negatives),
                "rejected":sum(x["outcome"]!="still_accepted" for x in negatives),
                "by_defect":{d:sum(x["defect"]==d for x in negatives) for d in sorted({x["defect"] for x in negatives})}},
            "measurand_verified":manifest.get("measurand_verified") is True,"production_approved":False,
            "note":"Offline candidate only; no automatic production promotion or chemical accuracy claim."}

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("manifest",type=Path);parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args();m=json.loads(args.manifest.read_text())
    result=train_manifest(m,args.manifest.parent)
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(result,indent=2,ensure_ascii=False,allow_nan=False))
    print(json.dumps({"status":result["status"],"test":result["test"]},indent=2))
if __name__=="__main__":main()
