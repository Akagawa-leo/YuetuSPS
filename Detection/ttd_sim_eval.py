"""Evaluate the mirrored side-camera inference on the original synthetic split."""
import json
import numpy as np
from ttd_calibrate import root,score
from ttd_model import NAMES,load,mirrored


def run():
    model,rules=load("sim")
    data=np.load(root/"sim.npz")
    use=data["split"]=="test"
    probs,tags=map(np.concatenate,zip(*(mirrored(model,tile[None]) for tile in data["x"][use])))
    stats={}
    for i,name in enumerate(NAMES):
        rule=rules[name]
        p=probs[:,i]*tags[:,i,None,None]**rule["tag_power"]
        results,_=score(p,(data["y"][use]&(1<<i))>0,rule,np.array([rule["area"]]))
        stats[name]=dict(all=results[0])
        print(name,results)
    (root/"sim_v2_test.json").write_text(json.dumps(stats,indent=2))


if __name__=="__main__":
    run()
