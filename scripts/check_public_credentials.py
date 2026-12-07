#!/usr/bin/env python3
"""Reject OSS credentials in releasable files without printing their values."""
import argparse
import csv
import json
import os
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
PATTERNS = (
    re.compile(rb'LTAI[A-Za-z0-9]{16,}'),
    re.compile(rb'''(?i)(?:accesskey[_ ]?secret|oss_access_key_secret)["']?\s*[:=]\s*["'][A-Za-z0-9/+]{20,}["']'''),
)


def local_secrets(root, csv_path=None):
    path = csv_path or os.getenv('VISION_OSS_CREDENTIALS_CSV')
    local = Path(root) / 'data/oss-storage.json'
    if not path and local.exists():
        path = json.loads(local.read_text()).get('credentialsCsv')
    values = [os.getenv(name, '') for name in ('OSS_ACCESS_KEY_ID','OSS_ACCESS_KEY_SECRET')]
    if path:
        with Path(path).open(encoding='utf-8-sig') as stream:
            row = next(csv.DictReader(stream))
        values.extend(row.get(name, '') for name in ('AccessKey ID','AccessKey Secret'))
    return [value.encode() for value in values if len(value) >= 12]


def assert_clean(paths, secrets=()):
    count = 0
    for path in paths:
        path = Path(path)
        if not path.is_file(): continue
        count += 1
        if re.fullmatch(r'(?i)accesskey.*\.csv', path.name):
            raise ValueError(f'Credential file must not be published: {path}')
        with path.open('rb') as stream:
            tail = b''
            while chunk := stream.read(1024 * 1024):
                data = tail + chunk
                if any(secret in data for secret in secrets) or any(pattern.search(data) for pattern in PATTERNS):
                    raise ValueError(f'Possible OSS credential in public file: {path}; value withheld')
                tail = data[-256:]
    return count


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--build', type=Path)
    parser.add_argument('--credentials-csv', type=Path)
    args = parser.parse_args()
    if args.build:
        paths = args.build.rglob('*')
    else:
        names = subprocess.check_output(['git','ls-files','--cached','--others','--exclude-standard','-z'],cwd=ROOT)
        paths = {ROOT / name.decode() for name in names.split(b'\0') if name}
    count=assert_clean(paths,local_secrets(ROOT,args.credentials_csv))
    print(json.dumps({'filesScanned':count,'credentialsFound':False}))
