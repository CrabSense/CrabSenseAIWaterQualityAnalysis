"""Inspect the external NO2 dataset; never publish it as a Sera model."""
import hashlib
import sys
from pathlib import Path
from openpyxl import load_workbook

p=Path(sys.argv[1])
if p.stat().st_size>2*1024*1024:
    raise ValueError("Unexpected workbook size")
print("Source: https://doi.org/10.5061/dryad.pj475")
print("SHA256:",hashlib.sha256(p.read_bytes()).hexdigest())
book=load_workbook(p,read_only=True,data_only=True)
for sheet in book:
    print("Sheet:",sheet.title,sheet.max_row,sheet.max_column)
    for row in sheet.iter_rows(min_row=1,max_row=min(15,sheet.max_row),max_col=min(12,sheet.max_column),values_only=True):
        print(row)
