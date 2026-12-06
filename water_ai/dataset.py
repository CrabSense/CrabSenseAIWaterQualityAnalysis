"""Build a traceable training manifest from human-reviewed standards.
No automatic labels from predictions; local private files only.
"""
import argparse,hashlib,json
from pathlib import Path
from datetime import datetime
from .schemas import Protocol
from .calibration import KITS,UNITS

DEFECTS={"empty_vial","misaligned","bubbles","dirty_glass","glare","defocus"}

def build(source,root):
    meta=source["domain"];Protocol.model_validate(meta["protocol"])
    a=meta["analyte"]
    if a not in KITS or meta["kit"].casefold()!=KITS[a].casefold() or meta["unit"] not in UNITS[a]:
        raise ValueError("Exact kit and measured unit required")
    required=("kit_revision","reagent_lot","camera_id","source_url","license")
    if any(not meta.get(k) for k in required):raise ValueError("Missing domain metadata")
    rows=[];groups={};hashes=set();ids=set()
    for row in source["samples"]:
        kind=row.get("label_kind","concentration")
        if kind=="optical_negative":
            if row.get("label_source")!="optical_review" or row.get("defect") not in DEFECTS or "concentration" in row:
                raise ValueError("Optical negative needs a reviewed defect and must not carry a concentration")
        elif kind!="concentration" or row.get("label_source") not in ("certified_standard","reference_lab"):
            raise ValueError("Independent verified concentration and reviewer required")
        if not row.get("reviewed_by") or not row.get("reference_id"):
            raise ValueError("Independent verified concentration and reviewer required")
        t=datetime.fromisoformat(row["reviewed_at"])
        if t.tzinfo is None:raise ValueError("Timezone-aware review required")
        group=row["preparation_id"];split=row["split"]
        if not group or split not in ("train","validation","test") or groups.get(group,split)!=split:
            raise ValueError("Preparation split leakage")
        groups[group]=split
        p=(root/row["path"]).resolve()
        if not p.is_relative_to(root.resolve()) or not p.is_file() or not 8<=p.stat().st_size<=5*1024*1024:
            raise ValueError("Invalid private image path")
        digest=hashlib.sha256(p.read_bytes()).hexdigest()
        if digest in hashes or row["media_id"] in ids:raise ValueError("Duplicate image or media")
        if row.get("sha256") not in (None,digest):raise ValueError("Image checksum mismatch")
        hashes.add(digest);ids.add(row["media_id"])
        rows.append({**row,"sha256":digest})
    return {**meta,"source_kind":"crabsense_measured","samples":rows,"dataset_sha256":hashlib.sha256(
        json.dumps({"domain":meta,"samples":rows},sort_keys=True,ensure_ascii=False,separators=(",",":")).encode()).hexdigest()}
def main():
    p=argparse.ArgumentParser();p.add_argument("reviewed",type=Path);p.add_argument("--output",type=Path,required=True);a=p.parse_args()
    if a.output.resolve().parent!=a.reviewed.resolve().parent:raise ValueError("Manifest must remain beside source (relative paths)")
    out=build(json.loads(a.reviewed.read_text()),a.reviewed.parent)
    a.output.write_text(json.dumps(out,indent=2,ensure_ascii=False,allow_nan=False))
    print(out["dataset_sha256"])
if __name__=="__main__":main()
