#!/usr/bin/env python3
"""Compare same-build execution-suite repeats; optional controlled-host gate."""
import argparse
import json
from pathlib import Path


def compare(before,after,max_regression=None):
    for key in ('schema','scope','host','tools','sources','runner_sha256','iterations','repeats','seed','random_programs','modes'):
        if before.get(key)!=after.get(key):raise ValueError('incompatible '+key)
    if before.get('skipped')!=0 or after.get('skipped')!=0 or before.get('mismatches')!=0 or after.get('mismatches')!=0:
        raise ValueError('complete passing qualifications required')
    if before.get('qualification')!=after.get('qualification'):raise ValueError('qualification changed')
    if set(before['benchmarks'])!=set(after['benchmarks']):raise ValueError('workload set changed')
    changes={};failures=[]
    for label,old in before['benchmarks'].items():
        new=after['benchmarks'][label]
        for key in ('words','iterations','qemu_sha256','native_c_sha256','output_sha256'):
            if old[key]!=new[key]:raise ValueError(label+': incompatible '+key)
        if {k:v['artifacts'] for k,v in old['compilation'].items()}!={k:v['artifacts'] for k,v in new['compilation'].items()}:
            raise ValueError(label+': generated binary changed')
        if set(old['medians_ns'])!=set(new['medians_ns']):raise ValueError('backend set changed')
        # This small program is a functional milestone, not a throughput test.
        if label=='freestanding-checksum':continue
        changes[label]={}
        for backend,old_time in old['medians_ns'].items():
            new_time=new['medians_ns'][backend]
            if old_time<=0 or new_time<=0:raise ValueError('invalid timing')
            percent=(new_time/old_time-1)*100;changes[label][backend]=percent
            if max_regression is not None and percent>max_regression:failures.append(f'{label}/{backend}: {percent:+.2f}%')
    return changes,failures


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('before',type=Path);p.add_argument('after',type=Path)
    p.add_argument('--max-regression-percent',type=float);args=p.parse_args()
    if args.max_regression_percent is not None and args.max_regression_percent<0:p.error('threshold must be nonnegative')
    changes,failures=compare(json.loads(args.before.read_text()),json.loads(args.after.read_text()),args.max_regression_percent)
    print(json.dumps(changes,indent=2))
    if failures:raise SystemExit('Regressions: '+', '.join(failures))

if __name__=='__main__':main()
