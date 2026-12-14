#!/usr/bin/env python3
"""Same-build ELF workload regression comparison with an optional timing gate."""
import argparse
import json
from pathlib import Path


def compare(before,after,threshold=None):
    for key in ('schema','host','iterations','repeats','modes','scope','tools','sources','runners','instruction_checks','memory_checks','qualification'):
        if before[key]!=after[key]:raise ValueError('incompatible '+key)
    if any(d.get('skipped')!=0 or d.get('mismatches')!=0 for d in (before,after)):raise ValueError('passing complete runs required')
    if set(before['workloads'])!=set(after['workloads']):raise ValueError('workload set changed')
    changes={};failures=[]
    for label,old in before['workloads'].items():
        new=after['workloads'][label]
        for key in ('words','function','entry','guest_memory_bytes','binaries'):
            if old[key]!=new[key]:raise ValueError(label+': changed '+key)
        a=old['benchmark'];b=new['benchmark']
        if a.get('budget')!=b.get('budget'):raise ValueError(label+': changed budget')
        for key in ('count','seed','output_sha256'):
            if a[key]!=b[key]:raise ValueError(label+': changed '+key)
        if set(a['medians_ns'])!=set(b['medians_ns']):raise ValueError('backend set changed')
        changes[label]={}
        for name,time in a['medians_ns'].items():
            new_time=b['medians_ns'][name]
            if time<=0 or new_time<=0:raise ValueError('invalid timing')
            percent=(new_time/time-1)*100;changes[label][name]=percent
            if threshold is not None and percent>threshold:failures.append(f'{label}/{name}: {percent:+.2f}%')
    return changes,failures


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('before',type=Path);p.add_argument('after',type=Path)
    p.add_argument('--max-regression-percent',type=float);args=p.parse_args()
    if args.max_regression_percent is not None and args.max_regression_percent<0:p.error('nonnegative threshold required')
    changes,failures=compare(json.loads(args.before.read_text()),json.loads(args.after.read_text()),args.max_regression_percent)
    print(json.dumps(changes,indent=2))
    if failures:raise SystemExit('Regressions: '+', '.join(failures))

if __name__=='__main__':main()
