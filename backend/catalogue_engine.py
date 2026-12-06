"""Small evidence reconciliation helpers; never infer legal applicability."""
from collections import defaultdict
from .catalogue_contracts import FACTS, PRIMARY, ACTORS, AUTHORITIES

def known(value):
    return value is not None and str(value).strip().casefold() not in {'', 'unknown', 'uncertain', 'none', 'not_stated', 'not_supplied', 'not_completed', 'not_applicable', 'n/a'}

class Context:
    def __init__(self, control, facts, case):
        self.control, self.facts, self.case = control, facts, case
        self.g=defaultdict(list)
        for row in facts: self.g[row['kind']].append(row)
        self.findings=[]
        scopes=self.g['catalogue_scope']
        valid=self.unique(scopes) and all(r['actor'] in ACTORS[control] and r['authority'] in AUTHORITIES[control]
            and r['review_status']=='confirmed' and self.text(r, 'owner scope_basis reviewed_by') and self.covers(r) for r in scopes)
        if control=='C16': valid=valid and all((r['authority']=='SEC')==(r['actor']=='capital_market_operator') for r in scopes)
        self.emit('scope', valid, 'Confirm the named actor, authority, owner, reviewed boundary and dated coverage; legal applicability stays pending.', scopes)
        rows=self.g[PRIMARY[control]]; ids={r['item'] for r in rows}; pops=self.g['catalogue_population']
        from .rules import instant
        valid=bool(ids) and self.unique(pops) and all(p['item_count']==len(ids) and known(p['scope_basis']) for p in pops)
        valid=valid and len({instant(r['at']) for r in pops+rows})==1 and all(known(x) for x in ids)
        self.emit('population',valid,'Reconcile the dated full selected population and item count; an empty population or sample is insufficient.',pops+rows)
        orphan=[r for r in facts if 'item' in r and r['item'] not in ids]
        if orphan: self.emit('population_reconciliation',False,'Reconcile evidence referring to undeclared items.',orphan,status='conflict')
        self.items=[]
        for identifier in sorted(ids):
            selected=[r for r in rows if r['item']==identifier]
            self.emit('item_identity',self.unique(selected) and all(self.text(r,' '.join(FACTS[PRIMARY[control]]['fields'])) for r in selected),
                'Resolve conflicting or incomplete selected item identities.',selected,{'item':identifier})
            self.items.append(selected[0])
    def rows(self, kind, **keys):
        return [r for r in self.g[kind] if all(r.get(k)==v for k,v in keys.items())]
    def unique(self, rows):
        if not rows: return False
        return len({tuple((k,str(v)) for k,v in sorted(r.items()) if k not in {'version','locator','at','kind'}) for r in rows})==1
    def text(self,row,keys): return all(known(row.get(k)) for k in keys.split())
    def covers(self,row): return row['valid_from']<=self.case['start']<=self.case['end']<=row['valid_until']
    def in_period(self,value):
        from .rules import instant
        from datetime import timezone, timedelta
        day=instant(value).astimezone(timezone(timedelta(hours=1))).date().isoformat()
        return self.case['start']<=day<=self.case['end']
    def actor(self): return self.g['catalogue_scope'][0]['actor'] if self.g['catalogue_scope'] else None
    def authority(self): return self.g['catalogue_scope'][0]['authority'] if self.g['catalogue_scope'] else None
    def emit(self,check,ok,message,rows=(),target=None,status=None):
        self.findings.append(dict(check=check,status='evidenced' if ok else status or 'unknown',message=message,
            citations=[dict(version=v,locator=l) for v,l in sorted({(r['version'],r['locator']) for r in rows})],
            **({'target':target} if target else {})))
    def check(self, kind, item, predicate, message, **keys):
        rows=self.rows(kind,item=item,**keys)
        # Corrections supplement immutable history; select by effective event time,
        # then evidence observation. Same-time contradictions cannot be overwritten.
        clocks=('checked_on','checked_at','reviewed_at','tested_at','effective_at','assessed_on','reviewed_on','observed_at','decided_at','performed_at')
        clock=next((key for key in clocks if rows and key in rows[0]),'at')
        from .rules import instant
        stamp=lambda r:instant(r[clock]) if clock.endswith('_at') or clock=='at' else r[clock]
        newest=max((stamp(r) for r in rows),default=None)
        immutable={'permission_record','transfer_basis_record','transfer_onward_basis','supplier_terms','regulatory_request',
            'self_assessment_review','api_handling','algorithm_schedule','capacity_target','platform_assurance_target',
            'usage_statement_request','channel_assignment','channel_requirement','scheme_schedule','scheme_review',
            'segmentation_decision','segmentation_boundary','release_authority','custody_entitlement','custody_approval','records_retention_rule'}
        current=rows if kind in immutable else [r for r in rows if stamp(r)==newest]
        valid=self.unique(current) and all(predicate(r) for r in current)
        self.emit(kind,valid,message,rows,dict(item=item,**keys))
        return current[0] if valid else None
    def population(self,kind,rows,count,identifier,item,**keys):
        ids={r[identifier] for r in rows}; parents=self.rows(kind,item=item,**keys)
        ok=bool(ids) and self.unique(parents) and all(p[count]==len(ids) for p in parents)
        self.emit(kind,ok,'Reconcile every selected '+identifier+' with the declared count.',parents+rows,dict(item=item,**keys))
        return ids
    def finish(self):
        ok=bool(self.findings) and all(f['status']=='evidenced' for f in self.findings)
        self.emit('operation',ok,'Evidence supports only the selected requirement, declared population and period. Human review and legal applicability remain separate.',self.facts)
        return self.findings
