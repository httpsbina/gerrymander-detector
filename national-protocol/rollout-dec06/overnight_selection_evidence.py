"""Certify a negative selection result only from complete, hash-verified trials."""
import hashlib
import json
from pathlib import Path


def elimination_evidence(root):
    weights = (0.25, 0.5, 0.75, 1.0, 1.5)
    selection = root / 'surcharge-selection'
    evidence = []
    for weight in weights:
        for state in ('NC', 'AL', 'TX', 'PA'):
            historical = state in ('NC', 'AL') and weight in (0.25, 0.75)
            parent = root / 'county-surcharge-104' if historical else selection
            cell = parent / state / str(weight)
            name = 'shares.json' if historical else 'occupancy.json'
            paths = [cell / f'chain-{i}' / name for i in range(8)]
            if not all(path.is_file() for path in paths):
                continue
            hashes = []
            joint = 0
            for i, path in enumerate(paths):
                raw = path.read_bytes()
                row = json.loads(raw)
                head = path.parent / '00003000' / 'receipt.json'
                if ((row['chain'], row['state'], row['weight'], row['retained']) != (i, state, weight, 2500)
                    or row['head'] != hashlib.sha256(head.read_bytes()).hexdigest()):
                    raise ValueError(f'Invalid trial receipt {path}')
                hits = row['both'] if historical else row['hits']['both']
                if not 0 <= hits <= 2500:
                    raise ValueError(f'Invalid joint count {path}')
                joint += hits
                hashes.append(hashlib.sha256(raw).hexdigest())
            if joint < 1000:
                evidence.append(dict(weight=weight, state=state, joint=joint, retained=20000, sha256=hashes))
                break
        else:
            return None
    return dict(weight=None, disqualifying_trials=evidence)
