"""Open in CQ-editor; select PART=1..6, edit parameters.json, then run.

The editor provides show_object. For terminal exports, run build.py instead.
"""
import sys
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parent))
from models import build

PART=1
result=build(PART)
if 'show_object' in globals():
    show_object(result,name=f'part_{PART:02}_rebuilt',options={'color':(0.27,0.62,0.84)})
