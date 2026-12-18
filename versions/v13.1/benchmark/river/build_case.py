"""Create the synthetic case in a NEW folder. Give the solver only its input/ directory."""
from pathlib import Path
import sys,tempfile
sys.dont_write_bytecode=True
from river import build
def write(path):
    path.mkdir(parents=True,exist_ok=False)
    files=build()[0]
    for rel,raw in files.items():
        p=path/"input"/rel
        p.parent.mkdir(parents=True,exist_ok=True)
        p.write_bytes(raw)
    return path/"input"

if __name__=="__main__":
    if len(sys.argv)==2:
        print(write(Path(sys.argv[1])))
    else:
        with tempfile.TemporaryDirectory() as tmp:
            p=write(Path(tmp)/"river")
            assert all((p/k).read_bytes()==v for k,v in build()[0].items())
            print("river fixture: OK")
