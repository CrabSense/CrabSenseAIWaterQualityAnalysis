"""Optional fixed-chamber fiducial registration and focus diagnostics.

A textured anchor fixed to the vial holder is required. This does NOT certify
liquid level, sample identity, or vial presence; those require labeled data.
"""
import base64,io
import numpy as np
from PIL import Image
from .vision import extract,reject

def gray(photo):
    with Image.open(io.BytesIO(base64.b64decode(photo.image_b64,validate=True))) as im:
        return np.asarray(im.convert("L"),dtype=np.float32)

def focus(patch):
    # Laplacian variance on textured fiducial, not homogeneous liquid.
    lap=patch[1:-1,2:]+patch[1:-1,:-2]+patch[2:,1:-1]+patch[:-2,1:-1]-4*patch[1:-1,1:-1]
    return float(np.var(lap))

def inspect_anchor(photo,reference_photo,protocol,roi,max_shift=4,min_correlation=.92,min_focus_ratio=.5):
    extract(photo,protocol);extract(reference_photo,protocol)
    a=gray(photo);b=gray(reference_photo)
    x,y,w,h=roi.x,roi.y,roi.width,roi.height
    if w>256 or h>256 or x<max_shift or y<max_shift or x+w+max_shift>protocol.width or y+h+max_shift>protocol.height:
        reject("anchor_geometry","Anchor must be <=256px and inside search margin")
    for q in (protocol.sample,protocol.reference):
        if x-max_shift<q.x+q.width and q.x<x+w+max_shift and y-max_shift<q.y+q.height and q.y<y+h+max_shift:
            reject("anchor_geometry","Anchor must be outside sample/reference ROI")
    template=b[y:y+h,x:x+w]
    baseline_focus=focus(template)
    centered=template-template.mean();norm=float(np.linalg.norm(centered))
    if norm<10 or template.std()<8 or baseline_focus<5:
        reject("anchor_texture","Reference anchor lacks measurable texture")
    best=(-2.,0,0);scores=[]
    for dy in range(-max_shift,max_shift+1):
        for dx in range(-max_shift,max_shift+1):
            patch=a[y+dy:y+dy+h,x+dx:x+dx+w]
            z=patch-patch.mean();den=float(np.linalg.norm(z))*norm
            score=float(np.sum(z*centered)/den) if den>1e-6 else -1.
            scores.append((score,dx,dy))
            if score>best[0]:best=(score,dx,dy)
    corr,dx,dy=best
    other=max((score for score,i,j in scores if abs(i-dx)>1 or abs(j-dy)>1),default=-1.)
    relative_focus=focus(a[y+dy:y+dy+h,x+dx:x+dx+w])/baseline_focus
    if corr<min_correlation or corr-other<.02:reject("anchor_mismatch","Anchor obscured, ambiguous or shifted beyond window")
    if relative_focus<min_focus_ratio:reject("focus","Fiducial focus below reference ratio")
    if dx!=0 or dy!=0:reject("camera_shift","Fiducial moved; align camera/holder before using fixed ROI")
    return {"status":"aligned","correlation":corr,"focus_ratio":relative_focus,"shift_px":[dx,dy],
            "vial_identity_verified":False,"liquid_level_verified":False}


def make_template(photo,protocol):
    """Only call after bounded optical decode. Sign compact raw grayscale template."""
    policy=protocol.geometry_policy;q=policy.anchor
    patch=gray(photo)[q.y:q.y+q.height,q.x:q.x+q.width].astype(np.uint8)
    if patch.std()<8 or focus(patch.astype(np.float32))<5:
        reject("anchor_texture","Calibration anchor lacks measurable texture")
    return base64.b64encode(patch.tobytes()).decode("ascii")

def require_geometry(photo,protocol,template):
    """Non-bypassable gate for a geometry-pinned calibration.
    Translation only; do not shift ROI automatically or claim liquid verification.
    """
    policy=protocol.geometry_policy
    if policy is None or not template:
        reject("geometry_policy","Missing signed geometry template")
    q=policy.anchor
    b=np.frombuffer(base64.b64decode(template,validate=True),dtype=np.uint8).reshape(q.height,q.width).astype(np.float32)
    # extract() has already validated image dimensions and mode at call sites.
    a=gray(photo)
    norm=float(np.linalg.norm(b-b.mean()))
    base_focus=focus(b)
    if norm<10 or base_focus<5:
        reject("anchor_texture","Invalid signed anchor")
    z=b-b.mean();scores=[]
    for dy in range(-policy.max_shift,policy.max_shift+1):
        for dx in range(-policy.max_shift,policy.max_shift+1):
            p=a[q.y+dy:q.y+dy+q.height,q.x+dx:q.x+dx+q.width]
            c=p-p.mean();den=float(np.linalg.norm(c))*norm
            scores.append((float(np.sum(c*z)/den) if den>1e-6 else -1.,dx,dy))
    corr,dx,dy=max(scores)
    other=max((s for s,i,j in scores if abs(i-dx)>1 or abs(j-dy)>1),default=-1.)
    if corr<policy.min_correlation or corr-other<.02:
        reject("anchor_mismatch","Anchor obscured, ambiguous or outside calibrated window")
    if dx!=0 or dy!=0:
        reject("camera_shift","Anchor moved: realign holder and camera")
    ratio=focus(a[q.y:q.y+q.height,q.x:q.x+q.width])/base_focus
    if ratio<policy.min_focus_ratio:
        reject("focus","Anchor focus below calibrated threshold")
    return {"status":"aligned","correlation":min(1.,corr),"focus_ratio":ratio,"shift_px":[dx,dy],
            "vial_identity_verified":False,"liquid_level_verified":False}
