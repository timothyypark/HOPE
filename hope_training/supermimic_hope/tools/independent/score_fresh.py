"""Run pinned six-stroke frozen scorer with independent launches and public commands."""
from pathlib import Path
import sys, os
# Reuse the checked scorer instrumentation including the seed and the motion metrics.
os.environ["OUTPUT"]="confirm_scores.csv" if os.environ.get("CONFIRM") else "new_scores.csv"
for k in ("CONFIDENCE","FOLLOWUP"):
    os.environ.pop(k,None)
code=Path('late.py').read_text().split('__file__=str(source)')[0]
exec(compile(code,'late.py','exec'))
from committed import modes_for
a=text.index('    verified =')
b=text.index('    import warp as wp',a)
text=text[:a]+'''    verified = None
    modes = modes_for(task,base,stream,mixed_six)
    base = next(iter(modes.values()))
'''+text[b:]
# The original task's heldout rows are storage slots only. Ground truth and commands
# come from the fresh flight. No teacher validity or inherited side labels are scored.
a=text.index('                        **(dict(has_verified_ik')
b=text.index('                        locked_side=',a)
text=text[:a]+text[b:]
a=text.index('                        late_swing_proxy=')
b=text.index('                        mesh_contact=',a)
text=text[:a]+text[b:]
text=text.replace("            family = task._reference_family()[:n].cpu().numpy()","""            family = task._reference_family()[:n].cpu().numpy().copy()
            # Use the public face orientation on the strike tick, including provisional strokes.
            face = bank.pose_tables[task.causal_pose.clamp_min(0),idx,0,:][:n].cpu().numpy()
            family = np.where(face[:,10]>0,face[:,10]-1,np.maximum(0,face[:,11]-1)).astype(int)""")
__file__=str(source)
exec(compile(text,str(source),"exec"))
