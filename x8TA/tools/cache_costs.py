#!/usr/bin/env python3
"""Measure fresh AOT construction and verified persistent-cache hits separately."""
import argparse
import json
import os
import shutil
from pathlib import Path
import time
import baseline
import execution_suite as suite
import instruction_oracle as oracle

ROOT=baseline.ROOT

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--qualification',type=Path,default=ROOT/'results/execution-suite-qualified.json')
    p.add_argument('--clang');p.add_argument('--linker')
    p.add_argument('--output',type=Path,default=ROOT/'results/execution-cache-costs.json');args=p.parse_args()
    q=json.loads(args.qualification.read_text())
    if q['skipped'] or q['mismatches']:raise RuntimeError('passing qualification required')
    for name,digest in q['sources'].items():
        if baseline.digest(ROOT/name)!=digest:raise RuntimeError('qualified source changed: '+name)
    clang=baseline.tool('clang',args.clang);linker=baseline.tool('ld.lld',args.linker)
    hashes={name:baseline.digest(path) for name,path in [('clang',clang),('linker',linker)]}
    for name,digest in hashes.items():
        if digest!=q['tools'][name]['sha256']:raise RuntimeError('qualified tool changed: '+name)
    os.sched_setaffinity(0,set(q['host']['affinity']))
    root=ROOT/'build'/('cache-costs-'+str(time.time_ns()));root.mkdir(parents=True)
    report=dict(schema=1,qualification_sha256=baseline.digest(args.qualification),
       timestamp_utc=time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime()),host=baseline.metadata(),
       scope='Python AOT emitter plus Clang assembler/linker; two adapters (shared library and executable), verified full-file hash cache hits; not a JIT or executable-memory cache',cases={})
    for label,b in q['benchmarks'].items():
        words=[int(w,16) for w in b['words']];report['cases'][label]={}
        for mode in suite.MODES:
            module,fn,binary,cold=suite.cached_compile(words,mode,clang,linker,root,hashes)
            if cold['cache_hit']:raise RuntimeError('fresh cache unexpectedly hit')
            if cold['artifacts']!=b['compilation'][mode]['artifacts']:raise RuntimeError('fresh build differs from qualified binaries')
            _,_,_,warm=suite.cached_compile(words,mode,clang,linker,root,hashes)
            if not warm['cache_hit']:raise RuntimeError('persistent lookup missed')
            cache=binary.parent
            report['cases'][label][mode]=dict(cold=cold,hit=warm,files_bytes={name:(cache/name).stat().st_size for name in ('code.S','code.so','code.elf','manifest.json')})
    # Corrupt copies, never a file already mapped by CDLL in this process.
    first_label=next(iter(q['benchmarks']));first_mode=next(iter(suite.MODES))
    sample=q['benchmarks'][first_label];words=[int(w,16) for w in sample['words']]
    key=report['cases'][first_label][first_mode]['cold']['key']
    report['cache_rejection_checks']=[]
    for damage in ('code.so','code.elf','identity'):
        trial=root/('reject-'+damage);destination=trial/'cache'/key
        shutil.copytree(root/'cache'/key,destination)
        if damage=='identity':
            manifest=destination/'manifest.json';data=json.loads(manifest.read_text())
            data['identity']['driver_sha256']='changed';manifest.write_text(json.dumps(data))
        else:
            artifact=destination/damage;data=bytearray(artifact.read_bytes());data[-1]^=1;artifact.write_bytes(data)
        try:suite.cached_compile(words,first_mode,clang,linker,trial,hashes)
        except RuntimeError as error:
            if not str(error).startswith(('cache identity mismatch','cache artifact changed:')):raise
            report['cache_rejection_checks'].append(dict(damaged=damage,rejected=True))
        else:raise RuntimeError('damaged cache accepted: '+damage)
    report['sources']={n:baseline.digest(ROOT/n) for n in ('tools/cache_costs.py','tools/execution_suite.py','tools/state_codegen.py','bench/codegen/suite_driver.c')}
    args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(json.dumps(report,indent=2)+'\n');print('Wrote',args.output)

if __name__=='__main__':main()
