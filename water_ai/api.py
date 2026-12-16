import asyncio
import hmac
import os
import logging
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool
from .schemas import CalibrationRequest, AnalyzeRequest, BatchRequest
from .calibration import fit, analyze, inspect_calibration, canonical, VERSION, GEOMETRY_VERSION
import hashlib
from contextlib import asynccontextmanager
from .vision import AnalysisError
from .catalog import catalog
from .schemas import InspectRequest, ControlRequest, ReplicateRequest, AmmoniaRequest
from .quality import inspect, check, replicates
from .ammonia import convert
from .thuy_phuoc import reference, lookup, CURRENT_REVISION
from .schemas import ThuyPhuocLookupRequest, ThuyPhuocReferenceRevision
from .metrics import metrics
from .geometry import inspect_anchor
from time import monotonic

app=FastAPI(title="CrabSense Water AI",version="1.0.0")
LOG=logging.getLogger("water_ai")
MAX_BODY=40*1024*1024
_slots=asyncio.Semaphore(2)
@asynccontextmanager
async def admission():
    try:
        await asyncio.wait_for(_slots.acquire(),timeout=5)
    except TimeoutError:
        raise HTTPException(503,"AI service busy; retry later",headers={"Retry-After":"5"})
    try:yield
    finally:_slots.release()
def keys():
    api=os.environ.get("WATER_AI_API_KEY","")
    signing=os.environ.get("WATER_AI_SIGNING_KEY","")
    if len(api)<32 or len(signing)<32 or api==signing:
        raise HTTPException(503,"Service credentials not configured")
    return api,signing.encode()
def authorize(request):
    api,secret=keys()
    if not hmac.compare_digest(request.headers.get("x-ai-key","").encode(),api.encode()):
        raise HTTPException(401,"Invalid service credential")
    return secret
@app.middleware("http")
async def observe(request,call_next):
    # Known routes only to keep metrics cardinality bounded.
    known={"/health","/ready","/v1/assays","/v1/calibrations/fit","/v1/analyze","/v1/batches/analyze",
           "/v1/images/inspect","/v1/calibrations/inspect","/v1/calibrations/validate","/v1/analyze/replicates","/v1/ammonia/convert","/v1/ammonia/thuy-phuoc/reference","/v1/ammonia/thuy-phuoc/lookup","/v1/models","/metrics"}
    route=request.url.path if request.url.path in known else "other"
    start=monotonic()
    try:
        response=await call_next(request)
        metrics.record(route,str(response.status_code),monotonic()-start)
        return response
    except Exception:
        metrics.record(route,"500",monotonic()-start)
        raise

async def body(request,cls):
    # Bound streamed bytes, not just untrusted Content-Length.
    parts=[];size=0
    try:
        async with asyncio.timeout(30):
            async for chunk in request.stream():
                size+=len(chunk)
                if size>MAX_BODY:raise HTTPException(413,"Request too large")
                parts.append(chunk)
    except TimeoutError:
        raise HTTPException(408,"Request body timed out")
    try:return cls.model_validate_json(b"".join(parts))
    except ValidationError as e:
        raise HTTPException(422,[{"loc":x["loc"],"type":x["type"],"msg":x["msg"]} for x in e.errors(include_input=False,include_context=False)])
@app.exception_handler(AnalysisError)
async def rejected(request,exc):
    return JSONResponse(status_code=422,content={"error":exc.code,"message":str(exc)})
@app.get("/health")
def health():
    keys()
    return {"status":"ready","algorithm":VERSION,"chemical_accuracy_validated":False}
@app.get("/v1/assays")
def assays(request:Request):
    authorize(request);return catalog()
@app.post("/v1/calibrations/fit")
async def calibrate(request:Request):
    key=authorize(request)
    async with admission():
        data=await body(request,CalibrationRequest)
        geometry = os.environ.get("WATER_AI_REQUIRE_GEOMETRY", "0").strip()
        if geometry not in {"0", "1"}:
            raise HTTPException(503, "Invalid geometry policy configuration")
        if geometry == "1" and data.protocol.geometry_policy is None:
            raise HTTPException(422,"Geometry policy required for new calibrations")
        return await run_in_threadpool(fit,data,key)
@app.post("/v1/analyze")
async def single(request:Request):
    key=authorize(request)
    async with admission():
        data=await body(request,AnalyzeRequest)
        return await run_in_threadpool(analyze,data,key)
@app.post("/v1/batches/analyze")
async def batch(request:Request):
    key=authorize(request)
    async with admission():
        data=await body(request,BatchRequest)
        async def one(sample):
            try:return await run_in_threadpool(analyze,sample,key)
            except AnalysisError as e:return {"analyte":sample.analyte,"media_id":sample.media_id,"status":"rejected","error":e.code,"message":str(e)}
            except Exception as e:
                LOG.error("Unexpected batch sample error: %s",type(e).__name__)
                return {"analyte":sample.analyte,"media_id":sample.media_id,"status":"rejected","error":"internal_error","message":"Analysis failed; retry or contact service operator"}
        results=await asyncio.gather(*(one(x) for x in data.samples))
        ok=sum(x["status"]=="estimated" for x in results)
        return {"batch_id":data.batch_id,"status":"completed" if ok==len(results) else "partial" if ok else "failed","results":results}

@app.get("/ready")
def ready():
    keys()
    return {"status":"ready","algorithm":VERSION,"chemical_accuracy_validated":False,
            "calibration_availability":"managed_by_backend"}
@app.get("/v1/models")
def models(request:Request):
    authorize(request)
    return {"models":[{"version":VERSION,"status":"supported_legacy","kind":"monotonic_calibration"},
                      {"version":GEOMETRY_VERSION,"status":"supported","kind":"geometry_gated_calibration"}],
            "experimental_models_served":False}
@app.get("/metrics")
def get_metrics(request:Request):
    authorize(request)
    return metrics.snapshot()
@app.post("/v1/images/inspect")
async def image_inspect(request:Request):
    authorize(request)
    async with admission():
        data=await body(request,InspectRequest)
        result=await run_in_threadpool(inspect,data.photo,data.protocol)
        if data.anchor_photo is not None:
            result["anchor"]=await run_in_threadpool(inspect_anchor,data.photo,data.anchor_photo,data.protocol,data.anchor_roi,data.anchor_max_shift)
        return result
@app.post("/v1/calibrations/validate")
async def validate_calibration(request:Request):
    key=authorize(request)
    async with admission():
        data=await body(request,ControlRequest)
        return await run_in_threadpool(check,data,key)
@app.post("/v1/analyze/replicates")
async def replicate_analysis(request:Request):
    key=authorize(request)
    async with admission():
        data=await body(request,ReplicateRequest)
        return await run_in_threadpool(replicates,data,key)
@app.post("/v1/ammonia/convert")
async def ammonia(request:Request):
    authorize(request)
    async with admission():
        data=await body(request,AmmoniaRequest)
        return convert(data)

@app.post("/v1/calibrations/inspect")
async def signed_inspection(request:Request):
    key=authorize(request)
    async with admission():
        data=await body(request,AnalyzeRequest)
        artifact,reading=await run_in_threadpool(inspect_calibration,data,key)
        return {"status":"optical_roi_pass","algorithm":artifact["algorithm"],
                "calibration_id":hashlib.sha256(canonical(artifact)).hexdigest(),"evidence":reading,
                "geometry_required":artifact["algorithm"]==GEOMETRY_VERSION,
                "vial_identity_verified":False,"liquid_level_verified":False}

@app.get("/v1/ammonia/thuy-phuoc/reference")
def thuy_phuoc_reference(request: Request, revision: ThuyPhuocReferenceRevision = CURRENT_REVISION):
    authorize(request)
    return reference(revision)

@app.post("/v1/ammonia/thuy-phuoc/lookup")
async def thuy_phuoc_lookup(request: Request):
    authorize(request)
    async with admission():
        data=await body(request,ThuyPhuocLookupRequest)
        return lookup(data)
