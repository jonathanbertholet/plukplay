"""Publish the finished collection as a separate private dataset and save its commit."""
import argparse
import json
import time
from huggingface_hub import HfApi, get_token
from progress import JOB, RELEASE, REPO, TARGET, update

def publish():
    dataset=JOB/'dataset'
    ready=json.loads((JOB/'ready.json').read_text())
    if ready['repo_id']!=REPO or ready['simulation']!=TARGET or not (dataset/'provenance/manifest.json').exists():
        raise ValueError('The completed apple-pick dataset is required.')
    if RELEASE=='synthetic_v1' and (ready['real'] or ready['episodes']!=ready['simulation']):
        raise ValueError('The synthetic release must contain exclusively simulated episodes.')
    receipt=JOB/'upload_receipt.json'
    if receipt.exists():
        saved=json.loads(receipt.read_text())
        update('Publication',f"Already published at {saved['commit'][:12]}.",upload='Published',url=saved['url'])
        return
    token=get_token()
    if not token:raise RuntimeError('No Hugging Face login is available.')
    api=HfApi(token=token)
    identity=api.whoami()['name']
    if identity!=REPO.split('/')[0]:
        raise RuntimeError(f'Hugging Face is signed in as {identity}; this dataset is addressed to {REPO.split("/")[0]}.')
    repo_args={'repo_id':REPO,'repo_type':'dataset'}
    claim=JOB/'created_hub_repo.json'
    url=f'https://huggingface.co/datasets/{REPO}'
    if claim.exists():
        state=json.loads(claim.read_text())
        if state['repo']!=REPO:raise RuntimeError('Saved destination does not match.')
        remote=api.dataset_info(REPO)
        if not remote.private:raise RuntimeError('Destination is no longer private.')
        if state['base']!=remote.sha:raise RuntimeError('The remote dataset changed since this run created it.')
    else:
        if api.repo_exists(**repo_args):raise RuntimeError(f'{REPO} already exists independently of this run.')
        api.create_repo(**repo_args,private=True,exist_ok=False)
        remote=api.dataset_info(REPO)
        if not remote.private:raise RuntimeError('Repository privacy differs from the requested publication setting.')
        state={'repo':REPO,'base':remote.sha}
        claim.write_text(json.dumps(state))
    update('Publication',f"Uploading {ready['episodes']} episodes to the separate private repository.",upload='Uploading',headline='Publishing the finished LeRobot dataset to Hugging Face.')
    mix=f"{ready['simulation']} simulated"
    if ready['real']:
        mix+=f" and {ready['real']} reviewed real"
    commit=api.upload_folder(**repo_args,folder_path=dataset,parent_commit=state['base'],
                             commit_message=f"Add {mix} single-apple demonstrations",
                             ignore_patterns=['.cache/**','*.tmp','.DS_Store'])
    saved={**ready,'url':url,'commit':commit.oid,'private':True}
    receipt.write_text(json.dumps(saved,indent=2))
    update('Publication',f"Published {ready['episodes']} episodes and {ready['frames']:,} frames · {commit.oid[:12]}",upload='Published',url=url,
           headline='Collection complete. The separate private dataset is available on Hugging Face.')
if __name__=='__main__':
    args=argparse.ArgumentParser();args.add_argument('--wait',action='store_true');flags=args.parse_args()
    if flags.wait:
        while not (JOB/'ready.json').exists():time.sleep(2)
    try:publish()
    except Exception as e:
        update('Publication',f'Upload needs attention ({type(e).__name__}). Local collection is retained.',upload='Pending',headline='The local collection is ready. Resolving publication.')
        raise
