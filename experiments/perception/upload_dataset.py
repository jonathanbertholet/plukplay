"""Upload the completed dataset to a new private Hugging Face repository."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import time

from huggingface_hub import HfApi, get_token

ROOT = Path(__file__).resolve().parents[2]
JOB = ROOT / 'data/background_augmentation_20261203'


def now():
    return datetime.now(timezone.utc).isoformat()


def update(**fields):
    status = json.loads((JOB / 'progress.json').read_text())
    message = fields.pop('message', None)
    status.update(fields, updated_at=now())
    if message:
        status['message'] = message
        status.setdefault('events', []).append({'time': time.strftime('%H:%M:%S'), 'message': message})
        print(message, flush=True)
    temporary = JOB / 'progress.json.tmp'
    temporary.write_text(json.dumps(status, indent=2))
    temporary.replace(JOB / 'progress.json')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--wait', action='store_true', help='Wait for the local processing job to finish.')
    args = parser.parse_args()
    if (JOB / 'QUALITY_REJECTED.json').exists():
        raise SystemExit('This version was rejected during mask review. Upload is disabled.')
    ready = JOB / 'local_dataset_ready.json'
    while not ready.exists():
        if not args.wait:
            raise SystemExit('The local dataset has not finished processing yet.')
        status = json.loads((JOB / 'progress.json').read_text())
        if status.get('status') == 'Failed':
            raise SystemExit('Processing failed; upload was not started.')
        time.sleep(2)
    local = json.loads(ready.read_text())
    token = get_token()
    if not token:
        update(status='Local dataset ready', phase='Upload needs Hugging Face sign-in', percent=98,
               finished_at=now(), message='Local dataset is complete. Sign in with hf auth login, then rerun upload_dataset.py.')
        return
    api = HfApi(token=token)
    identity = api.whoami()
    owner = local['repo_id'].split('/', 1)[0]
    if identity['name'] != owner:
        update(status='Local dataset ready', phase='Upload needs the dataset owner account', percent=98,
               finished_at=now(), message=f'Local dataset is complete. Sign in as {owner} to upload this separate dataset.')
        return
    update(status='Uploading', phase='Uploading the separate dataset to Hugging Face', percent=98,
           message='Uploading to a new private dataset repository; the original repository is untouched.')
    # Never overwrite an existing repository, including on an accidental rerun.
    if api.repo_exists(local['repo_id'], repo_type='dataset'):
        update(status='Local dataset ready', phase='Upload stopped: destination already exists', percent=98,
               finished_at=now(), message='The destination repository already exists. No existing Hub dataset was modified.')
        return
    repo = api.create_repo(repo_id=local['repo_id'], repo_type='dataset', private=True, exist_ok=False)
    update(hub_url=str(repo), message='Created the new private repository. Uploading videos, sensor data and provenance.')
    commit = api.upload_folder(repo_id=local['repo_id'], repo_type='dataset', folder_path=local['root'],
        commit_message='Add original demonstrations and conservative synthetic background variants',
        ignore_patterns=['.cache/**', '*.tmp', '*.part'])
    update(status='Complete', phase='Dataset created and uploaded', percent=100, finished_at=now(),
           hub_url=f"https://huggingface.co/datasets/{local['repo_id']}", hub_commit=commit.oid,
           message=f"Uploaded {local['episodes']} episodes and {local['frames']:,} frames to the separate private dataset.")
    (JOB / 'upload_receipt.json').write_text(json.dumps({'repo_id': local['repo_id'],
        'url': f"https://huggingface.co/datasets/{local['repo_id']}", 'commit': commit.oid,
        'private': True, 'uploaded_at': now()}, indent=2))


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        update(status='Local dataset ready', phase='Upload needs attention', percent=98,
               finished_at=now(), message=f'Local dataset is complete; upload stopped: {type(exc).__name__}: {exc}')
        raise
