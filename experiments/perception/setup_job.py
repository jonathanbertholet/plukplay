"""Create the dashboard and download the pinned, public source dataset."""
import concurrent.futures
import json
import os
from pathlib import Path
import shutil
import time
import urllib.request
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[2]
JOB = ROOT / 'data/background_augmentation_20261203'
REPO = 'jonathanb582/set_clean_20261203_131039'
TARGET = REPO + '_bgaug_v1'

def now():
    return datetime.now(timezone.utc).isoformat()

def write_status(status):
    status['updated_at'] = now()
    temp = JOB / 'progress.json.tmp'
    temp.write_text(json.dumps(status, indent=2))
    temp.replace(JOB / 'progress.json')

def main():
    for sub in ('source', 'backgrounds', 'previews', 'models', 'logs'):
        (JOB / sub).mkdir(parents=True, exist_ok=True)
    shutil.copyfile(Path(__file__).with_name('dashboard.html'), JOB / 'index.html')
    state = {'started_at': now(), 'status': 'Preparing', 'phase': 'Downloading source recordings',
             'percent': 1, 'source_repo_id': REPO, 'output_repo_id': TARGET,
             'output_root': str(JOB / 'dataset'), 'source_episodes': 20, 'output_episodes': 40,
             'completed_episodes': 0, 'processed_frames': 0, 'episodes': [], 'events': []}
    def event(message):
        state['events'].append({'time': time.strftime('%H:%M:%S'), 'message': message})
        state['message'] = message
        write_status(state)
    write_status(state)
    with urllib.request.urlopen('https://huggingface.co/api/datasets/' + REPO, timeout=30) as r:
        info = json.load(r)
    revision = info['sha']
    state['source_revision'] = revision
    (JOB / 'source_revision.json').write_text(json.dumps({'repo_id': REPO, 'revision': revision}, indent=2))
    paths = [s['rfilename'] for s in info['siblings'] if s['rfilename'] != '.gitattributes']
    event(f'Downloading {len(paths)} source files at revision {revision[:10]}.')
    def download(path):
        dest = JOB / 'source' / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.exists() and dest.stat().st_size:
            return path
        url = f'https://huggingface.co/datasets/{REPO}/resolve/{revision}/{path}'
        partial = dest.with_name(dest.name + '.part')
        for attempt in range(4):
            try:
                with urllib.request.urlopen(url, timeout=90) as response, partial.open('wb') as out:
                    shutil.copyfileobj(response, out, length=1024 * 1024)
                partial.replace(dest)
                return path
            except Exception:
                if attempt == 3:
                    raise
                time.sleep(2 * (attempt + 1))
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            futures = {pool.submit(download, p): p for p in paths}
            for i, future in enumerate(concurrent.futures.as_completed(futures), 1):
                path = future.result()
                state['percent'] = 1 + 8 * i / len(paths)
                event(f'Downloaded {i}/{len(paths)}: {path}')
        state['phase'] = 'Preparing background masks'
        state['percent'] = 10
        event('Source download complete. Original files are kept in a separate source folder.')
    except Exception as exc:
        state['status'] = 'Failed'
        event(f'Download failed: {type(exc).__name__}: {exc}')
        raise

if __name__ == '__main__':
    main()
