import json, os, re, html, urllib.request, pathlib, sys
root=pathlib.Path(__file__).resolve().parents[1]
config=json.loads((root/'sync/allowlist.json').read_text())
cache=root/'sync/cache.json'
data=json.loads(cache.read_text()) if cache.exists() else {}
errors=[]
report=[]
def fetch(url, accept='application/json'):
    req=urllib.request.Request(url,headers={'Accept':accept,'User-Agent':'INTRA-SYNC/1.0'})
    with urllib.request.urlopen(req,timeout=30) as r: return json.load(r)
def update(key,fn):
    old=data.get(key)
    try:
        value=fn()
        data[key]=value
        count=len(value) if isinstance(value,list) else 1
        report.append((key,'OK',count,'changed' if old!=value else 'unchanged'))
    except Exception as exc:
        errors.append(key)
        report.append((key,'ERROR',0,'cached' if old is not None else 'no cache'))
        print(f'WARNING {key}: {exc}',file=sys.stderr)
def releases(repo):
    assert re.fullmatch(r'INTRA-AI-LABS/[A-Za-z0-9_.-]+',repo)
    base='https://api.github.com/repos/'+repo
    if fetch(base)['private']: raise ValueError('Not public')
    return [{'tag':r['tag_name'],'date':r['published_at'][:10],'url':'https://github.com/'+repo+'/releases/tag/'+urllib.parse.quote(r['tag_name'],safe='')} for r in fetch(base+'/releases?per_page=30') if not r['draft'] and not r['prerelease'] and r['published_at']]
import urllib.parse
def publication(i):
    r=fetch(f'https://zenodo.org/api/records/{int(i)}'); m=r['metadata']; doi=r.get('doi') or m['doi']; assert re.fullmatch(r'10\.5281/zenodo\.\d+',doi)
    return {'title':m['title'],'date':m['publication_date'],'doi':doi,'authors':[a['name'] for a in m['creators']]}
for repo in config['repositories']: update('github:'+repo,lambda repo=repo:releases(repo))
for i in config['zenodo_records']: update('zenodo:'+str(i),lambda i=i:publication(i))
allowed={data[k]['doi'].lower() for k in data if k.startswith('zenodo:') and k[7:] in {str(i) for i in config['zenodo_records']}}
def orcid():
    r=fetch('https://pub.orcid.org/v3.0/'+config['orcid']+'/works','application/json'); found=set()
    for group in r.get('group',[]):
        for item in group.get('external-ids',{}).get('external-id',[]):
            if item.get('external-id-type')=='doi' and item.get('external-id-value','').lower() in allowed: found.add(item['external-id-value'].lower())
    return sorted(found)
update('orcid',orcid)
# Remove cached entries no longer approved.
keys={'github:'+r for r in config['repositories']}|{'zenodo:'+str(i) for i in config['zenodo_records']}|{'orcid'}
data={k:v for k,v in data.items() if k in keys}
if 'orcid' in data: data['orcid']=[d for d in data['orcid'] if d in allowed]
cache.write_text(json.dumps(data,ensure_ascii=False,sort_keys=True,indent=2)+'\n')
e=html.escape
for lang,path in [('en',root/'index.html'),('pl',root/'pl/index.html')]:
    pl=lang=='pl'; text=path.read_text(); blocks={'projects':[],'publications':[]}
    for repo in config['repositories']:
        rows=data.get('github:'+repo,[])
        if rows:
            r=rows[0]; blocks['projects'].append(f'<article class="card"><span class="status">{e(r["date"])}</span><h3>{e(repo.split("/")[1].upper())} {e(r["tag"])}</h3><a href="{e(r["url"],quote=True)}">'+('Najnowsze wydanie' if pl else 'Latest release')+' ↗</a></article>')
    for i in config['zenodo_records']:
        r=data.get('zenodo:'+str(i))
        if r:
            # Keep existing hand-authored publication and citation links intact.
            if r['doi'] in text.split('<!-- INTRA-SYNC publications START -->')[0]: continue
            blocks['publications'].append(f'<article class="card"><span class="status">{e(r["date"])}</span><h3>{e(r["title"])}</h3><p>{e(", ".join(r["authors"]))}</p><a href="https://doi.org/{e(r["doi"],quote=True)}">{e(r["doi"])} ↗</a></article>')
    for section,rows in blocks.items():
        start=f'<!-- INTRA-SYNC {section} START -->'; end=f'<!-- INTRA-SYNC {section} END -->'
        block=start+'\n'+('\n'.join(rows))+'\n'+end
        pattern=re.escape(start)+'.*?'+re.escape(end)
        if re.search(pattern,text,re.S): text=re.sub(pattern,lambda _:block,text,flags=re.S)
        else:
            m=re.search(r'<section\b[^>]*\bid=["\']'+section+r'["\'][^>]*>.*?</section>',text,re.S)
            if not m: raise ValueError(f'Missing section {section}')
            pos=m.end()-len('</section>'); text=text[:pos]+block+text[pos:]
    path.write_text(text)
if errors: print('Sources unavailable; retained approved cached values:',', '.join(errors))
lines=['## INTRA SYNC v1.1','', '| Source | Status | Records | Result |','|---|---|---:|---|']
for key,status,count,result in report:
    lines.append(f'| {key} | {status} | {count} | {result} |')
lines += ['',f'**Source status: {"PARTIAL" if errors and len(errors)<len(report) else "ERROR" if errors else "SUCCESS"}**']
if errors: lines.append('Source failure: workflow retains previous committed content.')
print('\n'.join(lines))
if os.environ.get('GITHUB_STEP_SUMMARY'):
    with open(os.environ['GITHUB_STEP_SUMMARY'],'a') as f: f.write('\n'.join(lines)+'\n')
if errors: sys.exit(2)
