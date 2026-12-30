"""Record state-office election source pages named in the precinct methodologies."""
import csv, hashlib, html, json, re, sys
from datetime import datetime,timezone
from pathlib import Path
from urllib.request import urlopen
from urllib.parse import urlsplit,urljoin
from urllib.error import HTTPError
HERE=Path(__file__).resolve().parent; R=HERE.parent
states=['TX','PA']+[r['state'] for r in csv.DictReader((R/'rdh-website/gate-summary.csv').open()) if r['state']!='CA']
extras={'TX':'https://www.sos.texas.gov/elections/historical/index.shtml','PA':'https://www.pa.gov/agencies/dos/resources/voting-and-elections-resources/voting-and-election-statistics/election-data','MO':'https://www.sos.mo.gov/elections/s_default','MA':'https://electionstats.state.ma.us','IN':'https://enr.indianavoters.in.gov','CO':'https://www.sos.state.co.us/pubs/elections/Results/Archives.html','MN':'https://www.sos.mn.gov/elections-voting/election-results/','KS':'https://www.sos.ks.gov/elections/elections-statistics.html','AZ':'https://azsos.gov/elections/results-data','NY':'https://elections.ny.gov/election-results','WI':'https://elections.wi.gov/elections/election-results','MD':'https://elections.maryland.gov/elections/archive/2024/General_Results/index.html','WA':'https://results.vote.wa.gov/results/20241105/export.html','OH':'https://www.ohiosos.gov/elections/election-results-and-data/2024-official-election-results/'}
def govt(url):
    host=urlsplit(url).hostname or ''
    return host.endswith('.gov') or bool(re.search(r'\.state\.[a-z]{2}\.us$',host))
with (HERE/'office-search.csv').open('w',newline='') as out:
 w=csv.writer(out);w.writerow(['state','url','status','retrieved_utc','sha256','relevant_links'])
 for s in states:
    p=HERE/'lineage'/s/'precinct-readme.txt'; notes=p.read_text(errors='replace') if p.exists() else ''
    urls=[url.rstrip('.,;') for url in re.findall(r'https?://[^\s)\]<>]+',notes) if govt(url)]
    url=extras.get(s) or next(iter(urls),'')
    now=datetime.now(timezone.utc).isoformat()
    if not url:w.writerow([s,'','no state office URL in methodology',now,'','']);continue
    try:
        with urlopen(url,timeout=10) as resp:data=resp.read()
        body=data.decode(errors='replace')
        path=HERE/'lineage'/s/'state-index.html';path.write_bytes(data)
        links=[]
        for href,title in re.findall(r'<a\b[^>]*?href=["\x27]([^"\x27]+)["\x27][^>]*>(.*?)</a>',body,re.S|re.I):
            title=' '.join(html.unescape(re.sub('<[^>]+>',' ',title)).split())
            if re.search('canvass|certified|president|official results|2020 general|2024 general',title,re.I):
                links.append((title,urljoin(url,href)))
        w.writerow([s,url,'retrieved index',now,hashlib.sha256(data).hexdigest(),json.dumps(links)])
    except (ValueError,OSError) as e:w.writerow([s,url,str(e),now,'',''])
    out.flush()
