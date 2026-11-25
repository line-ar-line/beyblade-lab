"""Meaningful parameter-change checks, performed only in memory."""
import copy,json
import cadquery as cq
from models import build,HERE


def main():
    p=json.loads((HERE/'parameters.json').read_text());base=build(2,p)
    changed=copy.deepcopy(p);changed['part_02']['bore_radius']+=.2
    edited=build(2,changed)
    probe=cq.Vector(p['part_02']['bore_radius']+.1,0,4)
    assert base.isInside(probe) and not edited.isInside(probe)
    assert edited.isValid() and len(edited.Solids())==1 and edited.Volume()<base.Volume()
    mirrored=copy.deepcopy(p);mirrored['part_06']['overrides']={'window_width':p['part_05']['window_width']+.5}
    edit6=build(6,mirrored);original6=build(6,p)
    assert edit6.isValid() and len(edit6.Solids())==1 and edit6.Volume()<original6.Volume()
    report={'part_02':{'edit':'bore_radius +0.2 mm','baseline_volume_mm3':base.Volume(),
            'edited_volume_mm3':edited.Volume(),'one_valid_solid':True,'probe_xyz_mm':probe.toTuple(),
            'probe_inside_before':True,'probe_inside_after':False},
            'part_06':{'edit':'independent override: window_width +0.5 mm',
            'baseline_volume_mm3':original6.Volume(),'edited_volume_mm3':edit6.Volume(),
            'one_valid_solid':True,'volume_decreased':True},
            'note':'Checks changed parameters in memory; delivered nominal files and parameters are unchanged.'}
    (HERE/'validation'/'parameter_edit_check.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(report,ensure_ascii=False))


if __name__=='__main__':main()
