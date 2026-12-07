#!/usr/bin/env python3
"""Plan removal of verified public binaries from Git; never delete local originals.

Run only after cutover/public verification. The resulting NUL-delimited pathspec
is for git rm --cached, after the project's mandatory peer/release coordination.
This script itself never stages files, changes ignores or deletes remote data.
"""
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from asset_storage import AssetStorage, MEDIA


def plan(root=ROOT):
    storage=AssetStorage(root)
    if not storage.enabled or not storage.entries:
        raise ValueError('Do not remove Git assets before OSS is enabled and verified')
    paths=[];size=0
    for raw in subprocess.check_output(['git','ls-files','-z'],cwd=root).split(b'\0'):
        if not raw:continue
        relative=raw.decode();public='/'+relative.removeprefix('publish/')
        if public not in storage.entries:continue
        source=root/relative
        if not source.is_file() and relative.startswith('publish/'):
            # Snapshot export may already have removed the redundant public copy;
            # verify against the retained CMS original before removing its index entry.
            source=root/relative.removeprefix('publish/')
        if not source.is_file() or not storage.source_matches(public,source):
            raise ValueError('Source changed or is missing: '+relative)
        paths.append(relative);size+=source.stat().st_size
    output=root/'output/oss-migration';output.mkdir(parents=True,exist_ok=True)
    (output/'cleanup-paths.bin').write_bytes(b'\0'.join(p.encode() for p in paths)+b'\0')
    patterns=['# Public media is synchronized by export_pages_snapshot.py before release.']
    for prefix in ('/static','/publish/media','/publish/brand_skills'):
        patterns.extend(prefix+'/**/*'+ext for ext in sorted(MEDIA))
    for prefix in ('/static/vendor','/static/icons'):
        patterns.extend('!'+prefix+'/**/*'+ext for ext in sorted(MEDIA))
    (output/'media-ignore-rules.txt').write_text('\n'.join(patterns)+'\n')
    result={'files':len(paths),'bytesRemovedFromCurrentGitTree':size,'localOriginalsKept':True,
            'remoteDeletes':False,'historyRewritten':False}
    (output/'cleanup-plan.json').write_text(json.dumps(result,indent=2));print(json.dumps(result))
    return result


if __name__=='__main__':plan()
