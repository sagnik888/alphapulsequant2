"""Static contract inventory for the unified Pro dashboard.

This is NOT a Windows GUI user-acceptance test; it deliberately reports
selector references separately from actual event execution and API coverage.
"""
from __future__ import annotations
from html.parser import HTMLParser
from pathlib import Path
import json
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
CONTROLS = {'input','button','select','textarea'}
class ControlParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.controls=[]
    def handle_starttag(self, tag, attrs):
        if tag not in CONTROLS: return
        x=dict(attrs)
        self.controls.append({'ordinal':len(self.controls)+1,'tag':tag,'id':x.get('id'),
            'name':x.get('name'), 'type':x.get('type'),
            'has_inline_event':any(k.startswith('on') for k in x),
            'has_data_action':any(k.startswith('data-') for k in x),
            'selector':(x.get('id') or ' '.join((x.get('class') or '').split()[:2]))[:100]})

def audit() -> dict:
    html=(ROOT/'webapp/index.html').read_text(encoding='utf-8')
    parser=ControlParser();parser.feed(html)
    scripts={p.name:p.read_text(encoding='utf-8') for p in (ROOT/'static').glob('*.js')}
    scripts['index.html inline']=re.sub(r'<(?:button|input|select|textarea)\b[^>]*>', '',html, flags=re.I)
    for row in parser.controls:
        ident=row['id']
        if ident:
            found=[name for name,code in scripts.items() if re.search(re.escape(ident), code)]
            row['source_references']=found
            row['static_reference_present']=bool(found)
        else:
            row['source_references']=[]
            row['static_reference_present']=None
        # A selector occurrence does not prove a click handler, nor a backend contract.
        row['end_to_end_wiring_certified']=False
    noid=[r for r in parser.controls if not r['id']]
    withid=[r for r in parser.controls if r['id']]
    return {'scope':'SOURCE_ONLY_NOT_RUNTIME_CERTIFICATION','control_count':len(parser.controls),
      'id_count':len(withid),'id_referenced_count':sum(r['static_reference_present'] for r in withid),
      'id_unreferenced':[r['id'] for r in withid if not r['static_reference_present']],
      'no_id_controls':len(noid),
      'no_id_without_inline_or_data_action':sum(not (r['has_inline_event'] or r['has_data_action']) for r in noid),
      'controls':parser.controls,
      'limitations':['Static reference does not establish real event handling','Delegated selectors and dynamic controls require separate browser tests',
                     'Backend field and setting persistence must be tested as complete request->response->DB roundtrips']}

if __name__=='__main__':
    data=audit()
    if '--write' in sys.argv:
        target=ROOT/'docs'/'V710_FRONTEND_CONTROL_INVENTORY.json'
        target.parent.mkdir(parents=True,exist_ok=True)
        target.write_text(json.dumps(data,indent=2,ensure_ascii=False),encoding='utf-8')
    print(json.dumps({k:v for k,v in data.items() if k not in ('controls','limitations')},indent=2))
