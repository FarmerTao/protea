"""CPU acceptance checks; never produce scientific outcomes."""
import json,sys
from pathlib import Path
from .config import ARMS,SEEDS,ORDERS
def main():
    assert len(ARMS)==5 and len(SEEDS)==3
    assert all(set(x)==set(ARMS) for x in ORDERS.values())
    out={'F0':'passed','logical_slots':len(ARMS)*len(SEEDS)*40,'placeholders':False}
    if len(sys.argv)>1 and sys.argv[1]!='spine':
        from .tests import check_bank,check_features,check_policy
        check_bank();check_features();check_policy();out.update(F1='passed',F2='passed',F3='CPU passed')
    print(json.dumps(out))
if __name__=='__main__':main()
