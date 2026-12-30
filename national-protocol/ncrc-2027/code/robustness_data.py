"""Verify parity rank intervals for both elections across all frozen poster tiers."""
import csv
import json
import sys
from pathlib import Path
from parity_panel import POSTER, ROOT, sha


def records(snapshot):
    output = []
    enacted = {}
    for tier in snapshot['tiers']:
        if tier['status'] != 'frozen':
            continue
        st, kind = tier['state'], tier['tier']
        base = ROOT/'enacted-results'
        stem = f'{st}-{kind}' if (base/f'{st}-{kind}-provenance.json').exists() else st
        source = base/f'{stem}-results.csv'
        proof = base/f'{stem}-provenance.json'
        info = json.loads(proof.read_text())
        assert sha(source) == info['results_sha256']
        name, = [s for s in tier['receipts'] if s.endswith('/manifest.json')]
        assert sha(ROOT/name) == tier['receipts'][name] == info['manifests'][name]
        manifest = json.loads((ROOT/name).read_text())
        assert (manifest['state'], manifest['tier'], manifest['status']) == (st, kind, 'frozen')
        n = 8*(manifest['steps'] - manifest['protocol']['burn_in'])
        with source.open() as stream:
            rows = [r for r in csv.DictReader(stream) if r['tier']==kind]
        for year in (2020,2024):
            key = f'pres{year}.parity_seats'
            pair = [r for r in rows if r['metric']==key]
            assert len(pair)==2 and len({r['plan'] for r in pair})==2
            for row in pair:
                assert row['state']==st and int(row['steps'])==manifest['steps']
                below,tied,above = [int(row[j]) for j in ('below','tied','above')]
                assert min(below,tied,above)>=0 and below+tied+above==n==int(row['n'])
                assert abs(100*(below+tied)/n-float(row['percent_at_or_below']))<1e-9
                value = float(row['enacted'])
                assert value.is_integer()
                assert enacted.setdefault((st,year,row['plan']),value)==value
                output.append(dict(state=st,tier=kind,year=year,plan=row['plan'],
                                   seats=int(value),draws=n,below=below,tied=tied,above=above,
                                   rank_low=100*below/n,rank_high=100*(below+tied)/n,
                                   midrank=100*(below+tied/2)/n,manifest_sha256=sha(ROOT/name),
                                   proof=str(proof.relative_to(ROOT)),proof_sha256=sha(proof),
                                   results_sha256=sha(source)))
    for st in {row['state'] for row in output}:
        assert len({row['plan'] for row in output if row['state']==st})==2
    return output


if __name__=='__main__':
    if sys.argv[1:]==['--check']:
        sys.path.insert(0,str(ROOT))
        import ncrc_snapshot as ns
        with (ROOT/'pilot-report.lock').open('a') as lock:
            ns.fcntl.flock(lock,ns.fcntl.LOCK_EX)
            data=records(ns.snapshot(min(ns.CUTOFF,ns.datetime.now(ns.timezone.utc))))
        print(len(data),'verified parity ranks',sorted({x['state'] for x in data}))
    elif not sys.argv[1:]:
        path=POSTER/'jan03-snapshot.json'
        data=records(json.loads(path.read_text()))
        payload=dict(snapshot_sha256=sha(path),script_sha256=sha(Path(__file__)),rows=data)
        (POSTER/'robustness-data.json').write_text(json.dumps(payload,indent=2)+'\n')
    else:
        raise SystemExit('Use --check for read-only preview')
