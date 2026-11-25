"""Descriptive opponent matrices and uncertainty clustered by launch seed."""
from collections import Counter, defaultdict
import hashlib
import math

import numpy as np


def assembly_stats(rows,identifier):
    relevant=[row for row in rows if row['status']=='complete' and identifier in row['scenario']['assemblyIds']]
    wins=sum(identifier in row['outcome']['winnerIds'] for row in relevant)
    draws=sum(row['outcome']['draw'] for row in relevant)
    losses=len(relevant)-wins-draws
    seeds=defaultdict(list)
    for row in relevant:
        seeds[int(row['scenario']['seed'])].append((float(identifier in row['outcome']['winnerIds']),.5 if row['outcome']['draw'] else float(identifier in row['outcome']['winnerIds'])))
    clusters=np.array([np.mean(values,axis=0) for _,values in sorted(seeds.items())]).reshape(-1,2)
    confidence=None
    if len(clusters):
        means=clusters.mean(axis=0)
        # A seed is the independent sampling unit. Side swaps, resource rules,
        # opponents and precisions sharing that seed are never treated as fresh
        # independent observations. Bounded means avoid degenerate zero-width
        # intervals after four seeds happen to all win or all draw.
        radius=math.sqrt(math.log(40)/(2*len(clusters)))
        confidence={'method':'two-sided Hoeffding bound for independent bounded seed-cluster means; fixed tested opponent pool','independentSeedCount':len(clusters),'unweightedSeedMeanWinRate':float(means[0]),'unweightedSeedMeanHalfDrawScore':float(means[1]),'winRate95':[max(0.,float(means[0]-radius)),min(1.,float(means[0]+radius))],'halfDrawScore95':[max(0.,float(means[1]-radius)),min(1.,float(means[1]+radius))],'note':'Conservative sampling bounds. They do not cover physics-model error, opponent-pool generalization, or systematic setup failures.'}
        if len(clusters)>=4:
            seed=int.from_bytes(hashlib.sha256(identifier.encode()).digest()[:8],'little')
            random=np.random.default_rng(seed)
            sampled=clusters[random.integers(0,len(clusters),(2000,len(clusters)))].mean(axis=1)
            confidence['bootstrapSeedMeanPercentiles95']={'winRate':np.percentile(sampled[:,0],[2.5,97.5]).tolist(),'halfDrawScore':np.percentile(sampled[:,1],[2.5,97.5]).tolist(),'replicates':2000,'note':'Diagnostic percentile bootstrap can be degenerate with small or uniform samples; use the bounded interval above when making broad claims.'}
    return {'wins':wins,'losses':losses,'draws':draws,'validMatches':len(relevant),'winRate':wins/len(relevant) if relevant else None,'halfDrawScore':(wins+.5*draws)/len(relevant) if relevant else None,'seedClusterUncertainty':confidence}


def aggregate(rows):
    identifiers=sorted({identifier for row in rows for identifier in row['scenario']['assemblyIds']})
    return {'matches':len(rows),'valid':sum(row['status']=='complete' for row in rows),'errors':sum(row['status']!='complete' for row in rows),'reasons':dict(Counter(row['outcome']['reason'] for row in rows)),'assemblies':{identifier:assembly_stats(rows,identifier) for identifier in identifiers}}


def summarize(records):
    rows=list(records)
    result=aggregate(rows)
    groups=defaultdict(list)
    for row in rows:
        pair=tuple(sorted(set(row['scenario']['assemblyIds'])))
        groups[pair].append(row)
    result['opponentMatrix']={' vs '.join(pair):aggregate(current) for pair,current in sorted(groups.items())}
    for field,key in [('pool','byPool'),('resourceMode','byResourceMode')]:
        current=defaultdict(list)
        for row in rows:
            value=row['scenario']['pairing'].get('pool','unlabelled') if field=='pool' else row['scenario'].get(field,'same-rpm')
            current[value].append(row)
        result[key]={name:aggregate(items) for name,items in sorted(current.items())}
    result['interpretation']=['Timeouts are draws, never wins assigned by remaining RPM. Solver/setup errors are invalid and excluded from scores.','Opponent matrices and holdout pools are reported separately. A score is conditional on the actual tested opponents and settings.','Confidence intervals cluster all variants sharing a launch seed. Small seed counts yield broad uncertainty even when observed scores look perfect.']
    return result
