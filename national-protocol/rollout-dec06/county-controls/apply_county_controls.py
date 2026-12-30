"""Prepare per-county control ledgers, compare raw allocations and run admitted bundles."""
import csv,hashlib,json,os,subprocess,sys
from pathlib import Path
import pandas as pd
from medsl_screen import screen
here=Path(__file__).resolve().parent
r=here.parent
n=r.parent
release=r/'surcharge-selection/reference-release'
source=n/'pilot-inputs/countypres_2000-2024.csv'
receipt=json.loads(source.with_suffix('.csv.receipt.json').read_text())
assert hashlib.sha256(source.read_bytes()).hexdigest()==receipt['sha256']
def pin(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def write_json(path,obj):path.write_text(json.dumps(obj,indent=2)+'\n')
def apply(state):
    source_dir=n/'pilot-data'/state if state in ('PA','TX') else r/'rdh-website'/state/'report-bundle'
    ctrl=json.loads((source_dir/'controls.json').read_text())
    ledger=[];controls={};complete=True
    official=here/'bundles'/state/'county_returns.csv'
    use_official=state in ('ID','MD','WA','NJ') and official.exists()
    if use_official:return
    for year in (2020,2024):
        try:report=screen(source,state,year)
        except Exception as e:
            write_json(here/f'{state}-{year}-screen.json',{'error':str(e)});complete=False;continue
        write_json(here/f'{state}-{year}-screen.json',report)
        within=all(v['within_materiality'] for v in report['comparisons'].values())
        primary=state=='PA' and year==2024
        existing=pd.read_csv(source_dir/'county_returns.csv',dtype={'county':str}).set_index('county') if primary else None
        for row in report['counties']:
            county=row['county']; field=f'pres{year}_{row["party"]}'
            status='screen only';value=row['votes'];authority='MEDSL'
            if state=='PA' and year==2020:
                official_2020=pd.read_csv(here/'PA-certified-2020.csv',dtype={'county':str}).set_index('county')
                value=int(official_2020.at[county,row['party']]);authority='Pennsylvania Department of State (official returns, pages 23-24)';status='use'
            elif primary:status='use';authority='Pennsylvania Department of State';value=int(existing.at[county,field])
            elif year==2020 and state=='KY' and county in {'21115','21119','21165','21203','21153'}:
                table=pd.read_csv(here/'ky-2020-official-extract.csv',dtype={'county':str}).set_index('county')
                value=int(table.at[county,row['party']]);authority='Kentucky State Board of Elections';status='use'
            elif not within:status='blocked: statewide FEC materiality'
            elif year==2020:
                readme=next((r/state).glob('readme_*_2020_gen_2020_blocks.txt')).read_text(errors='replace')
                if 'VEST' in readme:status='use'
            elif state not in ('MO','NY','KS') and (here/'lineage'/state/'precinct-readme.txt').exists():status='use'
            ledger.append(dict(year=year,county=county,party=row['party'],count=value,method=row['method'] if authority=='MEDSL' else 'official county total',source=authority,status=status))
            if status=='use':controls.setdefault(county,dict(county=county))[field]=value
            else:complete=False
    if ledger:pd.DataFrame(ledger).to_csv(here/f'{state}-county-sources.csv',index=False)
    if not complete:return
    out=here/'bundles'/state;out.mkdir(parents=True,exist_ok=True)
    for name in ctrl['files']:
        if name=='county_returns.csv':continue
        path=out/name
        if not path.exists():path.symlink_to(os.path.relpath(source_dir/name,out))
    county_path=out/'county_returns.csv'
    county=pd.DataFrame(controls.values()).set_index('county').sort_index()
    county.to_csv(county_path);ctrl['files'][county_path.name]=pin(county_path)
    docs=[source,here/f'{state}-county-sources.csv',r/'vest2020-doc.txt',here/'lineage'/state/'precinct-readme.txt']
    if state=='PA':docs.extend([here/'PA-certified-2020.csv',here/'pa-scotus-canvass.pdf',here/'pa-scotus-canvass.pdf.receipt.json'])
    if state=='KY':docs.append(here/'ky-2020-official-extract.csv')
    for path in docs:
        dest=out/path.name
        if not dest.exists():dest.symlink_to(os.path.relpath(path,out))
        ctrl['files'][path.name]=pin(path)
    ctrl['sources']['county_returns']=dict(url='https://doi.org/10.7910/DVN/VOQCHQ',file=county_path.name,county_source_ledger=f'{state}-county-sources.csv')
    if state=='PA':
        ctrl['sources']['county_returns']['url']='https://www.pa.gov/agencies/dos/resources/voting-and-elections-resources/voting-and-election-statistics/election-data'
        ctrl['sources']['county_returns']['certified_2020_exhibit']='pa-scotus-canvass.pdf'
    write_json(out/'controls.json',ctrl)
    if (out/'block_votes.csv.gz').exists():blocks=pd.read_csv(out/'block_votes.csv.gz',dtype={'county':str})
    else:blocks=pd.DataFrame(columns=['county',*county.columns])
    raw=blocks.groupby('county')[county.columns].sum(min_count=1).reindex(index=county.index,columns=county.columns)
    checks=[]
    for code,row in county.iterrows():
        for field,target in row.items():
            delta=float(target-raw.at[code,field]);checks.append(dict(county=code,field=field,raw=raw.at[code,field],control=target,delta=delta,material=(abs(delta)>100 and abs(delta)>0.01*target) if pd.notna(delta) else None))
    pd.DataFrame(checks).to_csv(here/f'{state}-block-comparison.csv',index=False)
    if state=='PA':
        upstream=pd.read_csv(r/'PA/precinct-source-comparison.csv',dtype={'county':str})
        upstream['control']=[county.at[v.county,'pres2020_'+('D' if v.candidate=='BIDEN' else 'R')] for v in upstream.itertuples()]
        for col in ('vest','precinct_bulk'):
            upstream[col+'_minus_control']=upstream[col]-upstream.control
        upstream.to_csv(here/'PA-upstream-comparison.csv',index=False)
    cmd=[sys.executable,'-Bu',str(here/'geometry_screened_gate.py'),str(release),state,'baseline',str(out.parent),str(n/'pilot-runs')]
    proc=subprocess.run(cmd,capture_output=True,text=True)
    content=proc.stdout if not proc.returncode else proc.stderr
    start=content.find('{')
    report=json.loads(content[start:]);write_json(here/f'{state}-medsl-gate.json',report)
    print(state,'enrolled' if not proc.returncode else 'blocked',flush=True)
if __name__=='__main__':
    for st in sys.argv[1:]:apply(st)
