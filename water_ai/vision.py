"""Bounded decoder and robust color features; no external image downloads."""
import base64
import binascii
import hashlib
import io
import warnings
import numpy as np
from PIL import Image, UnidentifiedImageError
from .schemas import Protocol, Photo

class AnalysisError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code=code

def reject(code,message):
    raise AnalysisError(code,message)

def conditions(photo: Photo,p: Protocol):
    if abs(photo.reaction_seconds-p.reaction_seconds)>p.tolerance_seconds:
        reject("reaction_time","Reaction time outside calibration window")
    if not p.min_salinity_ppt<=photo.salinity_ppt<=p.max_salinity_ppt:
        reject("salinity","Salinity outside calibration range")

def region(a,roi):
    # Deterministic grid; median and quantile spread resist isolated reflections.
    patch=a[roi.y:roi.y+roi.height:2,roi.x:roi.x+roi.width:2].reshape(-1,3).astype(np.float64)
    med=np.median(patch,axis=0)
    spread=(np.quantile(patch,.9,axis=0)-np.quantile(patch,.1,axis=0))/np.maximum(med,1)
    clipped=float(np.mean(np.any((patch<=2)|(patch>=253),axis=1)))
    return med,float(np.max(spread)),clipped

def extract(photo: Photo,p: Protocol):
    conditions(photo,p)
    try:
        raw=base64.b64decode(photo.image_b64,validate=True)
    except (binascii.Error,ValueError):
        reject("invalid_image","Invalid base64")
    if not 8<=len(raw)<=5*1024*1024:
        reject("image_size","Image must be at most 5 MiB")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error",Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(raw)) as im:
                if im.format not in ("JPEG","PNG") or im.size!=(p.width,p.height) or getattr(im,"n_frames",1)!=1:
                    reject("image_format","Expected single-frame JPEG/PNG with calibrated dimensions")
                if im.getexif().get(274,1)!=1:
                    reject("orientation","Image orientation differs from calibrated view")
                if "A" in im.getbands() or "transparency" in im.info:
                    if im.convert("RGBA").getchannel("A").getextrema()!=(255,255):
                        reject("transparency","Transparent pixels not allowed")
                # Camera must use fixed sRGB output, exposure and white balance.
                if im.mode not in ("RGB","RGBA","L","P"):
                    reject("image_mode","Unsupported camera color encoding")
                a=np.asarray(im.convert("RGB"))
    except AnalysisError:
        raise
    except (OSError,ValueError,Image.DecompressionBombError,Image.DecompressionBombWarning,UnidentifiedImageError):
        reject("invalid_image","Unable to decode sample")
    sample,sv,sc=region(a,p.sample)
    ref,rv,rc=region(a,p.reference)
    if np.any(ref<40) or np.any(ref>245) or np.any(sample<5) or np.any(sample>250) or sc>.05 or rc>.05 or sv>.35 or rv>.20:
        reject("image_quality","Dark, clipped or nonuniform ROI; recapture")
    ratios=sample/ref
    return {"sha256":hashlib.sha256(raw).hexdigest(),"media_id":photo.media_id,
            "sample_rgb":sample.tolist(),"reference_rgb":ref.tolist(),"ratios":ratios.tolist(),
            "sample_spread":sv,"reference_spread":rv,"clipped_fraction":max(sc,rc)}

def lighting(baseline,reading):
    a=np.asarray(baseline["reference_rgb"]);b=np.asarray(reading["reference_rgb"])
    if np.any(np.abs(b-a)>.1*a):
        reject("lighting_drift","Reference illumination changed more than 10%")
