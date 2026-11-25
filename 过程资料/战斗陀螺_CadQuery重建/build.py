"""Usage: python build.py [1 2 3 4 5 6]. All dimensions are millimetres."""
from pathlib import Path
import sys,json,time
from collections import Counter
import cadquery as cq
from OCP.Bnd import Bnd_Box
from OCP.BRepBndLib import BRepBndLib
from models import build

OUT=Path(__file__).resolve().parent

def run(part):
    t=time.monotonic();shape=build(part)
    dest=OUT/'STEP'/f'part_{part:02}_rebuilt.step'
    cq.exporters.export(shape,str(dest))
    shape.exportStl(str(OUT/'STL'/f'part_{part:02}_rebuilt.stl'),tolerance=.0005,
                    angularTolerance=.03,relative=False)
    # Read the actual interchange file back to verify export integrity.
    reread=cq.importers.importStep(str(dest)).val()
    assert reread.isValid() and len(reread.Solids())==1
    assert abs(reread.Volume()-shape.Volume())<max(1e-5,shape.Volume()*1e-8)
    # Ignore display triangulation when evaluating physical extents.
    obb=Bnd_Box();BRepBndLib.AddOptimal_s(shape.wrapped,obb,False,False)
    ext=list(obb.Get());dims=[ext[i+3]-ext[i] for i in range(3)]
    report={'part':part,'valid':shape.isValid(),'solids':len(shape.Solids()),'volume_mm3':shape.Volume(),
            'surface_area_mm2':shape.Area(),'bbox_mm':ext,
            'dimensions_xyz_mm':dims,'faces':len(shape.Faces()),
            'surface_types':dict(Counter(f.geomType() for f in shape.Faces())),
            'step_bytes':dest.stat().st_size,'step_readback_valid':reread.isValid(),
            'step_readback_volume_error_mm3':abs(reread.Volume()-shape.Volume()),'elapsed_seconds':time.monotonic()-t}
    (OUT/'validation'/f'part_{part:02}_build.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(report),flush=True)

if __name__=='__main__':
    for p in list(map(int,sys.argv[1:])) or range(1,7):run(p)
