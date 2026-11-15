"""Train a lightweight 2D glass/liquid keypoint benchmark on licensed real images.

Source: Adriaens et al., Glasses-in-the-Wild, DOI 10.5281/zenodo.17288503,
CC BY 4.0, repackaged by tlpss/gitw-256x256. Research-only, NOT a CrabSense
vial detector or concentration model. Does not use test labels for selection.
"""
import argparse
import hashlib
import json
from pathlib import Path
import numpy as np
from PIL import Image

SOURCE="https://huggingface.co/datasets/tlpss/gitw-256x256"
def image_features(path):
    with Image.open(path) as im:
        if im.size!=(256,256):raise ValueError("Expected 256x256 crop")
        gray=np.asarray(im.convert("L").resize((16,16),Image.Resampling.BILINEAR),dtype=float)/255
    return np.concatenate([gray.ravel(),np.abs(np.diff(gray,axis=0)).mean(axis=1),np.abs(np.diff(gray,axis=1)).mean(axis=0)])

def load_split(root,split,seen):
    folder=root/split
    files=list(folder.rglob("annotations.json"))
    if len(files)!=1:raise ValueError(f"Expected one COCO annotations.json for {split}: {files}")
    annotation=files[0];doc=json.loads(annotation.read_text())
    cats={c["id"]:c["keypoints"] for c in doc["categories"]}
    images={i["id"]:i for i in doc["images"]};xs=[];ys=[];used=set()
    for a in doc["annotations"]:
        info=images[a["image_id"]];names=cats[a["category_id"]]
        if "fluid_level" not in names:raise ValueError(f"Missing fluid_level: {names}")
        i=names.index("fluid_level");points=np.asarray(a["keypoints"],dtype=float).reshape(-1,3)
        x,y,visible=points[i]
        if visible<=0:continue
        if not 0<=x<=256 or not 0<=y<=256 or a["image_id"] in used:raise ValueError("Invalid keypoint or duplicate instance")
        used.add(a["image_id"])
        path=(annotation.parent/info["file_name"]).resolve()
        if not path.is_file():path=(folder/info["file_name"]).resolve()
        if not path.is_relative_to(folder.resolve()) or not path.is_file():raise ValueError("Missing or invalid path")
        digest=hashlib.sha256(path.read_bytes()).hexdigest()
        if digest in seen:
            print(f"Skip duplicate image from {split}")
            continue
        seen.add(digest)
        xs.append(image_features(path));ys.append([x/256,y/256])
    if len(xs)<10:raise ValueError("Not enough labeled images")
    return np.stack(xs),np.asarray(ys)

def fit(x,y,alpha):
    m=x.mean(axis=0);s=x.std(axis=0);s[s<1e-8]=1;z=(x-m)/s;b=y.mean(axis=0)
    w=np.linalg.solve(z.T@z+alpha*np.eye(z.shape[1]),z.T@(y-b))
    return m,s,b,w
def predict(model,x):
    m,s,b,w=model;return (x-m)/s@w+b
def score(y,p):
    d=(p-y)*256;return {"n":len(y),"mean_pixel_distance":float(np.linalg.norm(d,axis=1).mean()),"mae_y_px":float(np.abs(d[:,1]).mean())}

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("root",type=Path);parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--revision",required=True)
    args=parser.parse_args();seen=set()
    t,yt=load_split(args.root,"test",seen);v,yv=load_split(args.root,"val",seen);x,y=load_split(args.root,"train",seen)
    choices=[(a,fit(x,y,a)) for a in (.1,1.,10.,100.)]
    alpha,model=min(choices,key=lambda a:score(yv,predict(a[1],v))["mean_pixel_distance"])
    report={"status":"research_only","source":SOURCE,"revision":args.revision,
        "attribution":"Adriaens, Lips, De Coster, Verleysen and wyffels, Glasses-in-the-Wild Dataset (2025), DOI 10.5281/zenodo.17288503; CC BY 4.0",
        "feature_version":"gray16-grad-ridge-v1","alpha":alpha,"train_n":len(y),"validation":score(yv,predict(model,v)),
        "test":score(yt,predict(model,t)),"test_mean_baseline":score(yt,np.broadcast_to(y.mean(axis=0),yt.shape)),
        "model":{"mean":model[0].tolist(),"scale":model[1].tolist(),"intercept":model[2].tolist(),"weights":model[3].tolist()},
        "production_approved":False,"note":"Single drinking-glass crop benchmark, not vial QC or concentration; source split not guaranteed group-independent."}
    args.out.parent.mkdir(parents=True,exist_ok=True);args.out.write_text(json.dumps(report,indent=2))
    print(json.dumps({k:v for k,v in report.items() if k!="model"},indent=2))
if __name__=="__main__":main()
