#!/usr/bin/env python3
"""Fresh-process cold and persistent-cache ELF startup evidence.

Wall time includes Python startup and JSON reporting. The recorded QEMU wall
protocol writes a larger verification snapshot, so no startup speedup is inferred.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
import time
import baseline
import elf_image
import elf_suite
import instruction_oracle as oracle

ROOT=baseline.ROOT

def child(config):
    begin=time.perf_counter_ns();build=dict(elf=Path(config['elf']))
    runtime=elf_suite.new_runtime(build,Path(config['cache']),config['mode'],config['clang'],config['linker'],config['count'],config['seed'])
    result=runtime.run(config['budget']);elapsed=time.perf_counter_ns()-begin
    if result['status']:raise RuntimeError('child execution failed: '+str(result))
    names=elf_image.symbols(build['elf'].read_bytes());address,size=names['arena']
    state=runtime.buffer.raw[:800]+runtime.read(address,size)
    return dict(load_reset_run_ns=elapsed,result=result,output_sha256=hashlib.sha256(state).hexdigest(),
       regions=len(runtime.blocks),cache_hits=sum(e['cache_hit'] for e in runtime.events),translation_events=runtime.events)


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--qualification',type=Path,default=ROOT/'results/elf-suite-qualified.json')
    p.add_argument('--clang');p.add_argument('--linker');p.add_argument('--child-config',type=Path)
    p.add_argument('--output',type=Path,default=ROOT/'results/elf-startup.json');args=p.parse_args()
    if args.child_config:
        print(json.dumps(child(json.loads(args.child_config.read_text()))));return
    q=json.loads(args.qualification.read_text())
    if q['skipped'] or q['mismatches']:raise RuntimeError('complete passing qualification required')
    for name,digest in q['sources'].items():
        if baseline.digest(ROOT/name)!=digest:raise RuntimeError('qualified source changed: '+name)
    os.sched_setaffinity(0,set(q['host']['affinity']))
    clang=baseline.tool('clang',args.clang);linker=baseline.tool('ld.lld',args.linker)
    for name,path in [('clang',clang),('linker',linker)]:
        if baseline.digest(path)!=q['tools'][name]['sha256']:raise RuntimeError('qualified tool changed')
    root=ROOT/'build'/('elf-startup-'+str(time.time_ns()));root.mkdir(parents=True)
    report=dict(schema=1,timestamp_utc=time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime()),qualification_sha256=baseline.digest(args.qualification),host=baseline.metadata(),
       scope='Fresh Python processes; wall includes imports, adapter, hashing/loading, execution and JSON output; child load/reset/run excludes interpreter startup and output; paired cold and verified persistent hits; QEMU snapshot I/O differs, so no comparative startup speedup',cases={})
    for label,w in q['workloads'].items():
        elf=ROOT/'build/elf-suite'/(label+'.elf')
        if baseline.digest(elf)!=w['binaries']['elf']:raise RuntimeError('qualified ELF changed')
        report['cases'][label]={}
        b=w['benchmark']
        for mode in ('region32-linked','block32-linked'):
            cache=root/label/mode;configuration=dict(elf=str(elf),cache=str(cache),mode=mode,clang=clang,linker=linker,count=b['count'],seed=b['seed'],budget=b['budget'])
            config=root/(label+'-'+mode+'.json');config.write_text(json.dumps(configuration))
            results={}
            for phase in ('cold','persistent'):
                start=time.perf_counter_ns();data=oracle.invoke([sys.executable,str(Path(__file__).resolve()),'--child-config',str(config)],timeout=120)
                wall=time.perf_counter_ns()-start;value=json.loads(data);value['process_wall_ns']=wall
                if value['output_sha256']!=b['output_sha256']:raise RuntimeError('startup output differs from qualification')
                if phase=='cold' and value['cache_hits']:raise RuntimeError('cold cache was populated')
                if phase=='persistent' and value['cache_hits']!=value['regions']:raise RuntimeError('persistent cache missed')
                results[phase]=value
            report['cases'][label][mode]=results
    report['sources']={name:baseline.digest(ROOT/name) for name in ('tools/elf_startup.py',)}
    args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(json.dumps(report,indent=2)+'\n');print('Verified fresh-process cold and cached outputs; wrote',args.output)

if __name__=='__main__':main()
