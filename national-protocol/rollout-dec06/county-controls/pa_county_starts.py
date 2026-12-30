"""Authenticate and replay the eight county-tier start draws on PA's enrolled bundle."""
import csv
import json
import numpy as np


def prepare_starts(root, trial, compact, identity, bundle, campaign, locked_method, digest):
    selection=campaign.read(trial/'tier-selection.json')
    weight=locked_method.select(selection['rows'])
    assert weight==selection['weight']
    row=next(r for r in selection['rows'] if r['state']=='PA' and r['weight']==weight)
    trial_bundle=trial/'geography-bundles/PA'
    manifest=campaign.read(trial_bundle/'manifest.json')
    assert digest(trial_bundle/'units.npy')==manifest['arrays']['units.npy']
    np.testing.assert_array_equal(np.load(trial_bundle/'units.npy'),compact.ids)
    assert len(row['chains'])==8
    starts=[]
    for i,pin in enumerate(row['chains']):
        folder=trial/'PA'/str(weight)/f'chain-{i}'
        assert digest(folder/'occupancy.json')==pin
        record=campaign.read(folder/'occupancy.json')
        source=campaign.read(folder/'00000100/receipt.json')['identity']
        assert source['chain']==i and source['run']['bundle']==digest(trial_bundle/'manifest.json')
        start=record['starts']['counties']
        labels=np.full(len(compact.ids),-1)
        for part,head in campaign.segments(folder,3000,source):
            if len(starts)>i:continue
            with (part/'trace.csv').open() as traces,(part/'deltas.jsonl').open() as deltas:
                for trace,delta in zip(csv.DictReader(traces),deltas,strict=True):
                    for k,v in json.loads(delta).items():labels[int(k)]=v
                    if head==start['receipt'] and int(trace['step'])==start['step']:
                        np.testing.assert_array_equal(labels,start['labels'])
                        compact.audit_assignment(labels)
                        assert compact.tier_feasible(labels,'counties')
                        starts.append(dict(**start,trial_sha256=pin))
        assert head==record['head'] and len(starts)==i+1
    assert [s['chain'] for s in starts]==list(range(8))
    root.mkdir(parents=True,exist_ok=True)
    for name,value in [('selection',selection),('start-set',dict(state='PA',tier='counties',weight=weight,starts=starts))]:
        path=root/(name+'.json')
        if path.exists():assert campaign.read(path)==value
        else:campaign.dump(path,value)
    identity.update(selection_sha256=digest(root/'selection.json'),start_set_sha256=digest(root/'start-set.json'),compact_manifest_sha256=digest(bundle/'manifest.json'),surcharge=weight)
