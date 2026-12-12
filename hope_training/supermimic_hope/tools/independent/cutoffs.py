"""Run Zhao's held-out paired scorer with independent regeneration of 20 and 0 ms timelines."""
from pathlib import Path
import hashlib
import os
import sys

root=Path("../benchmark/hope_training/supermimic_hope").resolve()
source=root/"tools/real/paired_stream.py"
assert hashlib.file_digest(open("../model_100000.pt","rb"),"sha256").hexdigest()=="b55827d0b7447c3e12083aa55cb3aa9c10c346fceeb095b840aca169bb2bac89"
os.environ["HOPE_EXPERIMENT_TWO_PACKET"]="1"
os.environ["HOPE_VERIFIED_TEACHER_CACHE"]=str(Path("../teachers").resolve())
sys.path.insert(0,str(root))
from supermimic_hope.core import causal_stream as stream
import torch
import numpy as np
torch.manual_seed(37)
np.random.seed(37)

original=stream.timeline
def with_cutoff(events,cfg,*args,**kwargs):
    return original(events,dict(cfg,freeze_s=cutoff),*args,**kwargs)

# Restrict the change to the timeline constructor. Keep base, actor, rollouts,
# pose routing, scoring and selection from the pinned evaluator unchanged.
text=source.read_text()
a=text.index("    for mode, variant, first")
b=text.index("        modes[mode] = CausalBank(",a)
text=text[:a]+"""    for mode, variant, first in (("20ms","delayed",False),("0ms","delayed",False),("first_only","delayed",True)):
        globals()["cutoff"]={"20ms":.02,"0ms":0.,"first_only":.04}[mode]
        stream.timeline = with_cutoff
"""+text[b:]
sys.argv=[str(source),"../model_100000.pt","--worlds","128","--out",os.environ.get("OUTPUT","cutoffs.csv")]
__file__=str(source)
exec(compile(text,str(source),"exec"))
