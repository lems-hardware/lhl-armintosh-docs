#!/usr/bin/env python3
"""Compare compatible baseline records; timing failure is opt-in for controlled hosts."""
import argparse
import json
from pathlib import Path
import sys


def compare(before, after, limit):
    for field in ['schema', 'scope', 'host', 'iterations', 'seed', 'warmup_iterations',
                  'sources', 'binaries', 'tools']:
        if before[field] != after[field]:
            raise ValueError(f'incompatible baseline field: {field}')
    if set(before['summary']) != set(after['summary']):
        raise ValueError('workload set changed')
    failed, rows = False, []
    for kind, old in before['summary'].items():
        for backend in ['native', 'qemu_tcg_user']:
            new = after['summary'][kind][backend]
            ratio = new['median_ns'] / old[backend]['median_ns']
            rows.append((kind, backend, ratio))
            failed |= limit is not None and ratio > 1 + limit / 100
    return failed, rows


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('before', type=Path)
    p.add_argument('after', type=Path)
    p.add_argument('--max-regression-percent', type=float)
    a = p.parse_args()
    if a.max_regression_percent is not None and a.max_regression_percent < 0:
        p.error('regression percentage must be nonnegative')
    try:
        failed, rows = compare(json.loads(a.before.read_text()), json.loads(a.after.read_text()),
                               a.max_regression_percent)
    except (ValueError, KeyError) as e:
        sys.exit(str(e))
    for kind, backend, ratio in rows:
        print(f'{kind}/{backend}: elapsed ratio {ratio:.3f}x')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
