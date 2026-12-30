"""Prospective 1.0.5 amendment to the pinned campaign engine."""
from functools import wraps
from pathlib import Path
import hashlib
import json
import os
import tempfile
from unittest.mock import patch

from gerrychain.tree import ReselectException


class AllAdjacentPairsExhausted(RuntimeError):
    pass


def propose(native, partition, args, kwargs, record):
    rejected = set()
    method = kwargs['method']

    @wraps(method)
    def cut(graph, *cut_args, **cut_kwargs):
        try:
            return method(graph, *cut_args, **cut_kwargs, allow_pair_reselection=True)
        except ReselectException:
            pair = tuple(sorted({int(partition.assignment[node]) for node in graph}))
            if len(pair) != 2:
                raise ValueError('Cut search did not operate on one district pair')
            rejected.add(pair)
            adjacent = {tuple(sorted((int(partition.assignment[a]), int(partition.assignment[b]))))
                        for a, b in partition['cut_edges']}
            exhausted = rejected == adjacent
            record(pair, exhausted)
            if exhausted:
                raise AllAdjacentPairsExhausted('All adjacent district pairs exhausted') from None
            raise

    return native(partition, *args, **dict(kwargs, method=cut))


def publish(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile('w', dir=path.parent, delete=False) as tmp:
        json.dump(value, tmp, sort_keys=True)
        tmp.write('\n')
        tmp.flush()
        os.fsync(tmp.fileno())
    try:
        os.link(tmp.name, path)
    except FileExistsError:
        if json.loads(path.read_text()) != value:
            raise ValueError(f'Conflicting reselection record at {path}')
    finally:
        os.unlink(tmp.name)


def install(campaign, state, tier, stop_file):
    original = campaign.run_chain
    native = campaign.recom
    dump = campaign.dump
    source_hash = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()

    def audit_dump(path, obj):
        if path.name in ('decision.json', 'manifest.json'):
            obj = dict(obj, proposal_protocol='1.0.5', proposal_implementation_sha256=source_hash)
        dump(path, obj)

    campaign.dump = audit_dump

    def run(root, data, ident, run_tier, chain, goal, mark=None):
        step = 0
        events = []
        folder = root / f'chain-{chain}'

        def observe(phase, position):
            nonlocal step
            if phase in ('startup', 'logging'):
                step = position + 1
            if phase == 'commit':
                events.clear()
            if mark:
                mark(phase, position)

        def record(pair, exhausted):
            event = dict(protocol='1.0.5', state=state, tier=tier, chain=chain, step=step,
                         district_pair=list(pair), all_adjacent_pairs_exhausted=exhausted)
            if exhausted:
                publish(stop_file, event)
            publish(folder/'pair-events'/f'{step:08d}-{pair[0]}-{pair[1]}.json', event)
            events.append(event)

        def proposal(partition, *args, **kwargs):
            if stop_file.exists():
                raise AllAdjacentPairsExhausted('See the global pair-exhaustion receipt')
            return propose(native, partition, args, kwargs, record)

        def write(path, obj):
            if path.name == 'receipt.json' and path.parent.name == 'segment':
                meta = path.parent/'proposal.json'
                dump(meta, dict(protocol='1.0.5', implementation_sha256=source_hash,
                                parent=obj['parent'], reselections=events))
                obj['files'][meta.name] = campaign.digest(meta)
            dump(path, obj)

        with patch.object(campaign, 'recom', proposal), patch.object(campaign, 'dump', write):
            return original(root, data, ident, run_tier, chain, goal, observe)

    campaign.run_chain = run
