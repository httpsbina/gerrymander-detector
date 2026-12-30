"""Append a verified three-freeze table once and link each tier in status.csv."""
import csv, fcntl, io, json, os, sys, tempfile
from pathlib import Path
from parity_panel import ROOT, sha

def publish(path, text):
    if path.read_bytes()==text.encode():return
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as f:
        f.write(text.encode())
    os.chmod(f.name,path.stat().st_mode & 0o777)
    os.replace(f.name,path)

def label(k):
    metric={'observed_seats':'Democratic seats at observed votes','parity_seats':'Democratic seats at parity',
            'majority_threshold_pct':'majority threshold (%)','max_gain_1_5pp':'maximum gain within 1.5 points',
            'mean_distance_km':'Mean distance (km)','normalized_rms_radius':'Normalized RMS radius',
            'population_silhouette':'Population silhouette','mean_polsby_popper':'Mean Polsby–Popper'}
    year,_,key=k.partition('.')
    return year[4:]+' '+metric[key] if key else metric[k]

def proposal_version(m):
    if 'proposal_protocol' in m:
        return m['proposal_protocol']
    assert m['protocol']['version']=='1.0.3' and m['tier']=='baseline'
    return m['protocol']['version']


def finish(st):
    state={'UT':'Utah','TN':'Tennessee','NC':'North Carolina','AL':'Alabama','TX':'Texas'}[st]
    draft=ROOT.parent/'redraw-comparison-20261124/PAPER_RESULTS_DRAFT.md'
    status=ROOT/'status.csv'
    plans=json.loads(Path(__file__).with_name('reference-order.json').read_text())[st]
    rows=list(csv.DictReader(status.open()))
    tables=[]
    links=[]
    for tier in ('baseline','compactness','counties'):
        stem=f'enacted-results/{st}-{tier}'
        f=ROOT/(stem+'-results.csv')
        proof=ROOT/(stem+'-provenance.json')
        info=json.loads(proof.read_text())
        assert sha(f)==info['results_sha256']
        (path,h),=info['manifests'].items()
        p=ROOT/path
        assert sha(p)==h
        m=json.loads(p.read_text())
        assert (m['state'],m['tier'],m['status'],m['pass_count'])==(st,tier,'frozen',12)
        assert len(m['chain_heads'])==8 and m['protocol']['burn_in']==500
        audits=sorted(p.parents[1].glob('*/decision.json'))
        assert audits[-1]==p.with_name('decision.json') and sha(audits[-2])==m['confirming_previous_audit_sha256']
        assert all(json.loads(a.read_text())['pass_count']==12 for a in audits[-2:])
        assert sha(p.with_name('diagnostics.csv'))==m['diagnostics_sha256']
        n=(m['steps']-500)*8
        entries=list(csv.DictReader(f.open()))
        table={(r['plan'],r['metric']):r for r in entries}
        assert len(entries)==len(table)==24
        for r in entries:
            assert r['state']==st and r['tier']==tier and int(r['steps'])==m['steps']
            assert sum(int(r[k]) for k in ('below','tied','above'))==int(r['n'])==n
            assert abs(100*(n-int(r['above']))/n-float(r['percent_at_or_below']))<1e-9
        tables.append(table)
        row,=[x for x in rows if x['state']==st and x['tier']==tier]
        assert int(row['steps'])==m['steps'] and 'frozen' in row['status']
        row['enacted_results']=str(f.relative_to(ROOT))
        links.append(f"| {tier.title()} | {proposal_version(m)} | [{m['steps']:,}](../national-protocol/{path}) | {n:,} | [Counts](../national-protocol/{f.relative_to(ROOT)}) · [Hashes](../national-protocol/{proof.relative_to(ROOT)}) |")
    marker=f'<!-- ncrc {st} all frozen tiers -->'
    title=f'## {state} enacted maps against three frozen tiers'
    lines=[marker,title,'','Eight chains per tier · 500 burn-in steps per chain · percentages of retained draws at or below the enacted value, including ties.','',
           '| Map | Statistic | Enacted | Baseline (%) | Compactness (%) | County (%) |','|---|---|---:|---:|---:|---:|']
    for plan in plans:
        metrics=[k for ref,k in tables[0] if ref==plan]
        assert len(metrics)==12
        for k in metrics:
            rr=[t[plan,k] for t in tables]
            v,={float(r['enacted']) for r in rr}
            values=' | '.join(format(float(r['percent_at_or_below']),'.3f') for r in rr)
            lines.append(f'| {plan} | {label(k)} | {v:.7g} | {values} |')
    lines.extend(['','| Tier | Proposal version | Freeze step per chain | Retained draws | Receipts |','|---|---|---:|---:|---|',*links,'',f'<!-- end ncrc {st} all frozen tiers -->'])
    section='\n'.join(lines)
    old=draft.read_text()
    if marker not in old:
        assert title not in old
        publish(draft,old.rstrip()+'\n\n'+section+'\n')
    assert draft.read_text().count(section)==1
    out=io.StringIO(newline='')
    writer=csv.DictWriter(out,fieldnames=list(rows[0]),lineterminator='\r\n' if b'\r\n' in status.read_bytes() else '\n')
    writer.writeheader();writer.writerows(rows)
    publish(status,out.getvalue())
    print(st,'verified 72 comparisons, one draft entry')

if __name__=='__main__':
    with (ROOT/'pilot-report.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        finish(sys.argv[1])
