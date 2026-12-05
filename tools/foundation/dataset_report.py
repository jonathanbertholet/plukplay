"""Summarize local organizer demonstrations before selecting a training adapter."""

import argparse
import json
from pathlib import Path

import pyarrow.parquet as pq


def parquet_summary(paths):
    rows = 0
    schemas = {}
    for path in paths:
        parquet = pq.ParquetFile(path)
        rows += parquet.metadata.num_rows
        schema = tuple((field.name, str(field.type)) for field in parquet.schema_arrow)
        schemas[schema] = schemas.get(schema, 0) + 1
    return {'files': len(paths), 'rows': rows,
            'schemas': [{'files': count, 'columns': dict(schema)} for schema, count in schemas.items()]}


def report(path):
    if path.is_file() and path.suffix == '.parquet':
        return {'format': 'parquet', **parquet_summary([path])}
    if not path.is_dir():
        raise ValueError('Provide a local dataset directory or a .parquet file.')
    manifest = path / 'meta/info.json'
    if not manifest.is_file():
        parquets = sorted(path.rglob('*.parquet'))
        return {'format': 'parquet collection' if parquets else 'unknown',
                **parquet_summary(parquets),
                'video_files': sum(1 for _ in path.rglob('*.mp4'))}
    info = json.loads(manifest.read_text())
    features = info.get('features', {})
    return {'format': 'LeRobot-style metadata', 'version': info.get('codebase_version'),
            'robot_type': info.get('robot_type'), 'fps': info.get('fps'),
            'declared_episodes': info.get('total_episodes'), 'declared_frames': info.get('total_frames'),
            'action': features.get('action'), 'state': features.get('observation.state'),
            'cameras': {key: value for key, value in features.items()
                        if value.get('dtype') in ('image', 'video') or key.startswith('observation.images.')},
            'data': parquet_summary(sorted((path / 'data').rglob('*.parquet'))),
            'video_files': sum(1 for _ in (path / 'videos').rglob('*.mp4'))}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('dataset', type=Path)
    args = parser.parse_args()
    print(json.dumps(report(args.dataset), indent=2))
