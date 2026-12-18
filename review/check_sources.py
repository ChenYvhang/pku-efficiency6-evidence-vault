from pathlib import Path
import hashlib,json
root=Path(__file__).resolve().parent
for name,digest in json.loads((root/"inputs.json").read_bytes()).items():
    if hashlib.sha256((root/"raw"/name).read_bytes()).hexdigest()!=digest:
        raise SystemExit("Source checksum differs: "+name)
    print("OK",name)
