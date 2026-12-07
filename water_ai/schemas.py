from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator
from datetime import datetime

Analyte = Literal["NO2", "NO3", "NH3"]
Unit = Literal["mg/L NO2", "mg/L NO3", "mg/L NH3", "mg/L NH4", "mg/L TAN-N"]
class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
class Roi(Strict):
    x: int = Field(ge=0)
    y: int = Field(ge=0)
    width: int = Field(ge=16)
    height: int = Field(ge=16)
class GeometryPolicy(Strict):
    # A textured fiducial attached to the holder, not the liquid itself.
    anchor: Roi
    max_shift: int = Field(default=4,ge=1,le=8)
    min_correlation: float = Field(default=.92,ge=.85,le=.99)
    min_focus_ratio: float = Field(default=.5,ge=.4,le=1)
    @model_validator(mode="after")
    def size(self):
        if self.anchor.width>64 or self.anchor.height>64:
            raise ValueError("Anchor must be 16–64 pixels per side")
        return self
class Protocol(Strict):
    width: int = Field(ge=100, le=4096)
    height: int = Field(ge=100, le=4096)
    sample: Roi
    reference: Roi
    reaction_seconds: int = Field(ge=1, le=7200)
    tolerance_seconds: int = Field(ge=0, le=120)
    sample_volume_ml: float = Field(gt=0, le=1000)
    min_salinity_ppt: float = Field(ge=0, le=60)
    max_salinity_ppt: float = Field(ge=0, le=60)
    geometry_policy: GeometryPolicy | None = None
    @model_validator(mode="after")
    def geometry(self):
        a,b=self.sample,self.reference
        if self.width*self.height>8_000_000 or any(r.x+r.width>self.width or r.y+r.height>self.height for r in (a,b)):
            raise ValueError("Invalid image dimensions or ROI")
        if a.x<b.x+b.width and b.x<a.x+a.width and a.y<b.y+b.height and b.y<a.y+a.height:
            raise ValueError("ROIs overlap")
        if self.min_salinity_ppt>self.max_salinity_ppt or self.tolerance_seconds>self.reaction_seconds/4:
            raise ValueError("Invalid salinity or timing range")
        if self.geometry_policy:
            q=self.geometry_policy.anchor;m=self.geometry_policy.max_shift
            if q.x<m or q.y<m or q.x+q.width+m>self.width or q.y+q.height+m>self.height:
                raise ValueError("Anchor outside search margin")
            if any(q.x-m<r.x+r.width and r.x<q.x+q.width+m and q.y-m<r.y+r.height and r.y<q.y+q.height+m for r in (a,b)):
                raise ValueError("Anchor search region overlaps optical ROI")
        return self
class Photo(Strict):
    image_b64: str = Field(min_length=12,max_length=6_990_508)
    media_id: str = Field(min_length=1,max_length=128)
    reaction_seconds: int = Field(ge=0,le=7200)
    salinity_ppt: float = Field(ge=0,le=60)
class Standard(Photo):
    concentration: float = Field(ge=0,le=10000)
class CalibrationRequest(Strict):
    area_id: str = Field(min_length=1,max_length=128)
    camera_id: str = Field(min_length=1,max_length=128)
    analyte: Analyte
    unit: Unit
    kit: str = Field(min_length=1,max_length=120)
    kit_revision: str = Field(min_length=1,max_length=120)
    reagent_lot: str = Field(min_length=1,max_length=120)
    protocol: Protocol
    standards: list[Standard] = Field(min_length=3,max_length=12)
    validation: list[Standard] = Field(min_length=1,max_length=3)
    max_validation_error: float = Field(gt=0,le=1000)
    valid_until: datetime
class AnalyzeRequest(Photo):
    area_id: str = Field(min_length=1,max_length=128)
    camera_id: str = Field(min_length=1,max_length=128)
    analyte: Analyte
    reagent_lot: str = Field(min_length=1,max_length=120)
    calibration_token: str = Field(min_length=1,max_length=100000)
class BatchRequest(Strict):
    batch_id: str = Field(min_length=1,max_length=128)
    mode: Literal["scheduled","manual"]
    samples: list[AnalyzeRequest] = Field(min_length=1,max_length=3)
    @model_validator(mode="after")
    def distinct(self):
        names={x.analyte for x in self.samples}
        if len(names)!=len(self.samples) or len({x.media_id for x in self.samples})!=len(self.samples):
            raise ValueError("Duplicate channel or media ID")
        if len({x.area_id for x in self.samples})!=1:
            raise ValueError("All channels must share an area")
        if self.mode=="scheduled" and names!={"NO2","NO3","NH3"}:
            raise ValueError("Scheduled batches require all three analytes")
        return self

class InspectRequest(Strict):
    photo: Photo
    protocol: Protocol
    anchor_photo: Photo | None = None
    anchor_roi: Roi | None = None
    anchor_max_shift: int = Field(default=4,ge=1,le=8)
    @model_validator(mode="after")
    def anchor_pair(self):
        if (self.anchor_photo is None)!=(self.anchor_roi is None):
            raise ValueError("Anchor photo and ROI must be supplied together")
        return self
class ControlRequest(Strict):
    sample: AnalyzeRequest
    expected: float = Field(ge=0,le=10000)
    max_error: float = Field(gt=0,le=1000)
class ReplicateRequest(Strict):
    samples: list[AnalyzeRequest] = Field(min_length=2,max_length=5)
    max_range: float = Field(gt=0,le=1000)
    replicate_kind: Literal["same_preparation","independent_preparations"]
    @model_validator(mode="after")
    def unique_media(self):
        if len({s.media_id for s in self.samples})!=len(self.samples):
            raise ValueError("Replicate media must be distinct")
        return self
class AmmoniaRequest(Strict):
    value: float = Field(ge=0,le=10000)
    unit: Literal["mg/L TAN-N","mg/L total ammonia as NH3","mg/L NH4","mg/L NH3"]
    ph: float = Field(ge=6,le=9.5)
    temperature_c: float = Field(ge=10,le=35)
    salinity_ppt: float = Field(ge=1,le=35)
    sample_at: datetime
    ph_at: datetime
    temperature_at: datetime
    salinity_at: datetime
    max_age_seconds: int = Field(default=300,ge=1,le=900)

ThuyPhuocReferenceRevision = Literal["thuy-phuoc-photo-card-v1", "owner-nh4-photo-20261207-v2"]

class ThuyPhuocLookupRequest(Strict):
    # Legacy callers receive an unavailable v1 response, never a silent v2 lookup.
    reference_revision: ThuyPhuocReferenceRevision = "thuy-phuoc-photo-card-v1"
    sample_id: str = Field(min_length=1,max_length=128)
    media_id: str = Field(min_length=1,max_length=128)
    value: float = Field(ge=0,le=10000)
    input_basis: Literal["chart","table_row"]
    ph: float = Field(ge=0,le=14)
    sample_at: datetime
    ph_at: datetime
    temperature_c: float | None = Field(default=None,ge=-10,le=60)
    temperature_at: datetime | None = None
    max_age_seconds: int = Field(default=10,ge=1,le=300)
    @model_validator(mode="after")
    def temperature_pair(self):
        if (self.temperature_c is None)!=(self.temperature_at is None):
            raise ValueError("Temperature and timestamp must be supplied together")
        return self
