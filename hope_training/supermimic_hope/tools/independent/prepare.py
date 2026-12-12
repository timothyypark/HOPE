"""Reconstruct an offline simulation harness without changing either checkout."""
from pathlib import Path
import re
import hashlib
import zipfile

repo = Path("../benchmark")
archive = repo / "research/model400/20261118-followup/model400-supergate-v5.zip"
if hashlib.sha256(archive.read_bytes()).hexdigest() != "95f27a97825d8d3f67ebf077c398835e2022ea159a6444069bdad24d74c8a85f":
    raise ValueError("unexpected benchmark archive")
with zipfile.ZipFile(archive) as z:
    def read(name):
        return z.read("model400-supergate-v5/reproduction/status-backend/" + name)
    Path("physics.hpp").write_bytes(read("physics.hpp"))
    cpp = read("native_batch.cpp").decode()

# Use a simulation clock per environment, isolated from the physical Runner.
name = "a3_pingpong/pp_planner_input.hpp"
header = (repo/"a3_deploy/a3_deploy_example/src/a3/a3_deploy_onnx_ref/include"/name).read_text()
header = header.replace("inline double PpNowWallSec()", "inline thread_local double simulation_time_s=0;\ninline double PpNowWallSec()")
for clock, base in [("Wall", 1800000000), ("Steady", 1000)]:
    header, n = re.subn(r"inline double PpNow"+clock+r"Sec\(\) \{.*?\n\}",
                        "inline double PpNow"+clock+"Sec() { return "+str(base)+". + simulation_time_s; }", header, flags=re.S)
    assert n == 1
out = Path("include") / name
out.parent.mkdir(parents=True, exist_ok=True)
out.write_text(header)

def replace(old, new):
    global cpp
    if cpp.count(old) != 1:
        raise ValueError(old)
    cpp = cpp.replace(old, new)

replace('#include "physics.hpp"', '#include "physics.hpp"\n#include "hope_planner_cpp/return_spin/solution.hpp"')
replace("fh_support{-.68,-.24},bh_support{-.24,.28}", "fh_support{-.92,-.275},bh_support{-.275,.661}")
replace(",-.24,.04,last_side", ",-.275,.04,last_side")
replace("ic.adaptive.policy_tick_s=.02;", """ic.adaptive.policy_tick_s=.02;
  ic.adaptive.first_valid=true;
  ic.adaptive.stream_period_s=.02;
  ic.commit_gate_x=2.2;""")
replace("planner=std::make_unique<hp::RacketTargetPlanner>", "hp::load_return_timing_yaml(ss.planner_yaml,pc);planner=std::make_unique<hp::RacketTargetPlanner>")
replace("auto bs=est.estimate();", """if(update.snapshot.carried_spin.valid && update.snapshot.carried_spin.own_bounce)
    est.set_free_flight_spin(update.snapshot.carried_spin.omega_rad_s);
  auto bs=est.estimate();""")
replace("home.plane_x,spin.estimate()", "home.plane_x,spin.estimate(),update.snapshot.carried_spin")
replace("auto cmd=planner->plan(strike,hp::Vec3(2.055,-.7625,0),.5);", """auto cmd=planner->plan(strike,pc.target_land,pc.delta_t_flight);
  const auto& snap=update.snapshot;
  auto obs=hp::return_spin::observe(snap.samples.data(),snap.sample_count);
  auto input=hp::return_spin::inputs(strike,bs,*predictor,snap.carried_spin,obs,snap.latest_sample()->source_time_s);
  if(input.in_domain) {
    auto corrected=planner->plan(hp::return_spin::effective_target(strike,input),pc.target_land,pc.delta_t_flight);
    if(corrected.valid)cmd=corrected;
  }
  """)
replace("std::uint64_t(current+1),1}", "std::uint64_t(current+1),std::uint64_t(r.valid_plans+1)}")
replace("sample.sequence=base_sequence;", "sample.sequence=std::llround(d->time*250)+1;")
replace("sample.orientation_valid=true;", "sample.orientation_valid=false;")
# Retain compact time series and impact diagnostics.
for stream in ["trajectory","observations","control_state","feet","planned_state","posture"]:
    replace("  "+stream+'.open(ss.out+', 'if(std::getenv("HOPE_DETAIL"))'+stream+'.open(ss.out+')
Path("native_batch.cpp").write_text(cpp)
