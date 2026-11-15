"""Offline immutable research catalog. Never loads candidates into inference."""
import argparse,hashlib,json,re
from pathlib import Path
from datetime import datetime,timezone
def register(report,root):
    data=json.loads(report.read_text())
    if data.get("status")!="research_only" or data.get("production_approved") is not False:
        raise ValueError("Only explicit unapproved research reports accepted")
    raw=report.read_bytes();digest=hashlib.sha256(raw).hexdigest()
    root.mkdir(parents=True,exist_ok=True)
    target=root/(digest+".json")
    entry={"id":digest,"status":"research_only","registered_at":datetime.now(timezone.utc).isoformat(),
           "report":data,"report_sha256":digest}
    if not target.exists():
        with target.open("x") as f:json.dump(entry,f,ensure_ascii=False,indent=2,allow_nan=False)
    return digest
def main():
    p=argparse.ArgumentParser();p.add_argument("report",type=Path);p.add_argument("--registry",type=Path,required=True);a=p.parse_args()
    print(register(a.report,a.registry))
if __name__=="__main__":main()
