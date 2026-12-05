"""Download the public, pinned SAM 2.1 tiny model for foreground mask repair."""
import json
from pathlib import Path
import shutil
import time
import urllib.request

JOB = Path(__file__).resolve().parents[2] / 'data/background_augmentation_20261203'
REPO = 'facebook/sam2.1-hiera-tiny'
REVISION = 'de431c4043854a71d8101e17995dfe596bf101a5'

def main():
    model = JOB / 'models/sam2'
    model.mkdir(parents=True, exist_ok=True)
    paths = ['config.json', 'preprocessor_config.json', 'processor_config.json',
             'video_preprocessor_config.json', 'model.safetensors']
    for path in paths:
        target = model / path
        if target.exists() and target.stat().st_size:
            continue
        print('Downloading', path, flush=True)
        url = f'https://huggingface.co/{REPO}/resolve/{REVISION}/{path}'
        temp = target.with_name(target.name + '.part')
        for attempt in range(4):
            try:
                with urllib.request.urlopen(url, timeout=90) as r, temp.open('wb') as out:
                    shutil.copyfileobj(r, out, length=1024 * 1024)
                temp.replace(target)
                break
            except Exception:
                if attempt == 3:
                    raise
                time.sleep(2 * (attempt + 1))
    (model / 'provenance.json').write_text(json.dumps({'repo_id': REPO, 'revision': REVISION}, indent=2))
    print('SAM 2.1 tiny model downloaded.', flush=True)

if __name__ == '__main__':
    main()
