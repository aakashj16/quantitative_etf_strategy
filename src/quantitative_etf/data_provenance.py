"""Content hashes and reproducibility metadata for local inputs."""
import hashlib
from pathlib import Path
from datetime import datetime, timezone


def fingerprint(path):
    p = Path(path)
    if p.is_dir():
        return {str(f.relative_to(p)): fingerprint(f) for f in sorted(p.rglob('*')) if f.is_file()}
    return {'name': p.name, 'sha256': hashlib.sha256(p.read_bytes()).hexdigest(), 'bytes': p.stat().st_size}


def manifest(inputs, assumptions):
    return {'prepared_utc': datetime.now(timezone.utc).isoformat(),
            'inputs': {k:fingerprint(v) for k,v in inputs.items() if v is not None},
            'assumptions': assumptions}
