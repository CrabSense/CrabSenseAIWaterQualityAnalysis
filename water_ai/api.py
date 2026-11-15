import asyncio
import hmac
import os
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool
from .schemas import CalibrationRequest, AnalyzeRequest, BatchRequest
from .calibration import fit, analyze, VERSION
from .vision import AnalysisError
from .catalog import catalog

app=FastAPI(title="CrabSense Water AI",version="1.0.0")
MAX_BODY=40*1024*1024
_slots=asyncio.Semaphore(2)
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
async def body(request,cls):
    # Bound streamed bytes, not just untrusted Content-Length.
    parts=[];size=0
    async for chunk in request.stream():
        size+=len(chunk)
        if size>MAX_BODY:raise HTTPException(413,"Request too large")
        parts.append(chunk)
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
    async with _slots:
        data=await body(request,CalibrationRequest)
        return await run_in_threadpool(fit,data,key)
@app.post("/v1/analyze")
async def single(request:Request):
    key=authorize(request)
    async with _slots:
        data=await body(request,AnalyzeRequest)
        return await run_in_threadpool(analyze,data,key)
@app.post("/v1/batches/analyze")
async def batch(request:Request):
    key=authorize(request)
    async with _slots:
        data=await body(request,BatchRequest)
        async def one(sample):
            try:return await run_in_threadpool(analyze,sample,key)
            except AnalysisError as e:return {"analyte":sample.analyte,"media_id":sample.media_id,"status":"rejected","error":e.code,"message":str(e)}
        results=await asyncio.gather(*(one(x) for x in data.samples))
        ok=sum(x["status"]=="estimated" for x in results)
        return {"batch_id":data.batch_id,"status":"completed" if ok==len(results) else "partial" if ok else "failed","results":results}
