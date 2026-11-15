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
    @model_validator(mode="after")
    def geometry(self):
        a,b=self.sample,self.reference
        if self.width*self.height>8_000_000 or any(r.x+r.width>self.width or r.y+r.height>self.height for r in (a,b)):
            raise ValueError("Invalid image dimensions or ROI")
        if a.x<b.x+b.width and b.x<a.x+a.width and a.y<b.y+b.height and b.y<a.y+a.height:
            raise ValueError("ROIs overlap")
        if self.min_salinity_ppt>self.max_salinity_ppt or self.tolerance_seconds>self.reaction_seconds/4:
            raise ValueError("Invalid salinity or timing range")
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
