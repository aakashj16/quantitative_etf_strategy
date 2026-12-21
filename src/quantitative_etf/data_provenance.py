"""Content hashes and reproducibility metadata for local inputs."""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import warnings

PROVENANCE_SCHEMA_VERSION = 2


def sha256_file(path):
    """Return hex SHA-256 digest for a file."""
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def fingerprint(path):
    p = Path(path)
    if p.is_dir():
        return {str(f.relative_to(p)): fingerprint(f) for f in sorted(p.rglob('*')) if f.is_file()}
    return {'name': p.name, 'sha256': sha256_file(p), 'bytes': p.stat().st_size}


def manifest(inputs, assumptions, outputs=None):
    payload = {
        'schema_version': PROVENANCE_SCHEMA_VERSION,
        'prepared_utc': datetime.now(timezone.utc).isoformat(),
        'inputs': {k: fingerprint(v) for k, v in inputs.items() if v is not None},
        'assumptions': assumptions,
    }
    if outputs is not None:
        payload['output_sha256'] = {
            Path(item).name: sha256_file(item)
            for item in outputs
            if Path(item).is_file()
        }
    return payload


def verify_provenance(directory, required_files, *, allow_legacy_provenance=False):
    """Verify prepared output CSV checksums against provenance.json."""
    root = Path(directory)
    prov_path = root / 'provenance.json'
    try:
        prov = json.loads(prov_path.read_text(encoding='utf-8'))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError(f'Missing or unreadable provenance.json: {exc}') from exc
    if not isinstance(prov, dict):
        raise ValueError('Invalid provenance.json structure')

    schema_version = prov.get('schema_version')
    output_hashes = prov.get('output_sha256')
    if schema_version is not None:
        if schema_version != PROVENANCE_SCHEMA_VERSION:
            raise ValueError(f'Unsupported provenance schema_version: {schema_version}')
        if not isinstance(output_hashes, dict) or not output_hashes:
            raise ValueError('Provenance missing output_sha256 checksums')
    elif output_hashes is None:
        if not allow_legacy_provenance:
            raise ValueError(
                'Legacy provenance.json lacks output_sha256 checksums; '
                'pass allow_legacy_provenance=True to load unverified legacy data'
            )
        warnings.warn(
            'Loading legacy prepared dataset without output_sha256 provenance verification',
            UserWarning,
            stacklevel=2,
        )
        return {'provenance_verified': False, 'provenance_status': 'legacy_unverified_outputs'}
    elif not isinstance(output_hashes, dict) or not output_hashes:
        raise ValueError('Invalid provenance output_sha256 mapping')

    missing = [name for name in required_files if name not in output_hashes]
    if missing:
        raise ValueError(f'Provenance output_sha256 missing required files: {missing}')

    for name, expected in output_hashes.items():
        if not isinstance(name, str) or Path(name).name != name or not isinstance(expected, str):
            raise ValueError(f'Invalid provenance output entry: {name}')
        target = root / name
        if not target.is_file():
            raise ValueError(f'Provenance output file missing on disk: {name}')
        actual = sha256_file(target)
        if actual != expected:
            raise ValueError(f'Provenance checksum mismatch for {name}')

    return {'provenance_verified': True, 'provenance_status': 'verified_v2'}
