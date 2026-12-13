#!/usr/bin/env python3
"""Verify pinned local research inputs; does not download or modify them."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys

root = Path(__file__).resolve().parents[1]
lock = json.loads((root / 'research/sources.lock.json').read_text())
try:
    for repo in lock['repositories']:
        directory = root / repo['path']
        actual = subprocess.check_output(['git', '-C', str(directory), 'rev-parse', 'HEAD'], text=True).strip()
        if actual != repo['commit']:
            raise ValueError(f'revision changed: {repo["name"]}')
        for relative, expected in repo['files'].items():
            if hashlib.sha256((directory / relative).read_bytes()).hexdigest() != expected:
                raise ValueError(f'source changed: {repo["name"]}/{relative}')
    original = lock['original_translator']
    data = subprocess.check_output(['git', '-C', str(root / lock['repositories'][0]['path']),
                                    'show', original['commit'] + ':' + original['path']])
    if hashlib.sha256(data).hexdigest() != original['sha256']:
        raise ValueError('original translator digest mismatch')
except (OSError, ValueError, subprocess.SubprocessError) as e:
    sys.exit(str(e))
print('Pinned revisions and recorded file hashes match.')
