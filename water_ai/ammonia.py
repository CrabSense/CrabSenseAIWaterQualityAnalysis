"""Equilibrium estimate, not an assay or a crab toxicity threshold."""
from datetime import datetime,timezone
from .vision import reject

SOURCE="https://www.waterboards.ca.gov/bay_delta/docs/cmnt081712/srcsd/engleatt2.pdf"
def convert(req):
    # All sensor readings must be time-aligned with the water sampling event.
    times=[req.sample_at,req.ph_at,req.temperature_at,req.salinity_at]
    if any(t.tzinfo is None for t in times):
        reject("sensor_time","Use timezone-aware timestamps")
    if any(abs((t-req.sample_at).total_seconds())>req.max_age_seconds for t in times[1:]):
        reject("sensor_time","Environmental readings are not aligned to sample")
    if any((t-datetime.now(timezone.utc)).total_seconds()>60 for t in times):
        reject("sensor_time","Future sensor timestamps")
    # Saltwater regression, 1 atm. Restricted engineering domain for coastal RAS.
    t=req.temperature_c+273.15
    ionic=19.9273*req.salinity_ppt/(1000-1.005109*req.salinity_ppt)
    pka=9.245+.116*ionic+.0324*(298-t)+.0415/t
    fraction=1/(1+10**(pka-req.ph))
    n=14.00674; h=1.00794
    if req.unit=="mg/L TAN-N":
        tan_n=req.value
    elif req.unit=="mg/L total ammonia as NH3":
        tan_n=req.value*n/(n+3*h)
    elif req.unit=="mg/L NH4":
        tan_n=req.value*n/(n+4*h)/(1-fraction)
    else: # input free NH3 already; do not reinterpret as total
        tan_n=req.value*n/(n+3*h)/fraction
    nh3_n=tan_n*fraction
    return {"status":"estimated","method":"epa-1989-saltwater-whitfield-regression","source":SOURCE,
            "free_nh3_mg_l":nh3_n*(n+3*h)/n,"free_nh3_n_mg_l":nh3_n,"tan_n_mg_l":tan_n,
            "unionized_fraction":fraction,"pka":pka,"sample_at":req.sample_at.isoformat(),
            "assumptions":"1 atm; saline equilibrium; pH scale and kit measurand must be verified; not a toxicity decision"}
