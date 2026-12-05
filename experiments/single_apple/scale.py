"""Expand v1 by generating new successful, independently seeded single-pick episodes."""
import argparse
import collections
import concurrent.futures
import fcntl
import json
import multiprocessing
import os
from pathlib import Path
import shutil

from collect import CELLS, Expert, MechArmTwin, Miss, np, mujoco, station
from progress import DASH, JOB, RELEASE, ROOT, STAGE, TARGET, update

V1 = ROOT / 'data/apple_pick_one_v1'

def append_attempt(record):
    with (JOB/'attempts.jsonl').open('a') as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        f.write(json.dumps(record)+'\n')

def prepare():
    DASH.mkdir(parents=True,exist_ok=True)
    STAGE.mkdir(exist_ok=True)
    for name in ('real-example.mp4','sim-example.mp4','station.jpg','real-clip-review.csv'):
        if not (DASH/name).exists(): shutil.copy2(V1/'dashboard'/name,DASH/name)
    shutil.copy2(Path(__file__).with_name('dashboard.html'),DASH/'index.html')
    shutil.copy2(V1/'real_review.json',JOB/'real_review.json')
    for src in (V1/'staging').iterdir():
        dest=STAGE/src.name
        if not dest.exists():shutil.copytree(src,dest,copy_function=os.link)
    cells=collections.Counter()
    for path in STAGE.glob('sim_*/episode.json'):
        cells[json.loads(path.read_text())['cell']]+=1
    if not (JOB/'attempts.jsonl').exists():
        shutil.copy2(V1/'attempts.jsonl',JOB/'attempts.jsonl')
    rejected=sum(not json.loads(l)['accepted'] for l in (JOB/'attempts.jsonl').read_text().splitlines())
    update('Collection',f"Starting from {sum(cells.values())} completed simulated picks and 24 reviewed physical clips.",
           accepted=sum(cells.values()),cells=dict(cells),target=TARGET,real=24,rejected=rejected,
           headline="Collecting 125 successes in each of eight layouts for v2.")
    for level,layout,basket in CELLS:
        station(level,layout)
        cell='_'.join((level,layout,basket))
        example=DASH/f'example_{cell}.mp4'
        if not example.is_symlink():example.symlink_to(f'../staging/sim_{cell}_005/standing_cam.mp4')

def vary_scene(t, rng, prefilled):
    # Work in the model's preallocated free bodies, exclusively at the episode reset.
    attached=[f for f in t.fruits if f.get('role')!='preload' and f['kind']!='apple']
    if rng.random()<.75:
        pear=rng.choice([i for i,f in enumerate(attached) if f['kind']=='pear'])
        orange=rng.choice([i for i,f in enumerate(attached) if f['kind']=='orange'])
        a,b=attached[pear],attached[orange]
        locations=[t.data.qpos[f['qadr']:f['qadr']+3].copy() for f in (b,a)]
        for f,pos in zip((a,b),locations,strict=True):
            t.data.qpos[f['qadr']:f['qadr']+3]=pos
            t.model.site_pos[f['anchor_id']]=pos
    for basket in t.config['baskets']:
        name=basket['name']
        count=int(prefilled) if name=='red' else rng.choice([0,1,2],p=[.62,.28,.10])
        contenders=[f for f in t.fruits if f.get('role')=='preload' and f['basket']==name]
        for f in contenders[:count]:
            pos=t.model.body_pos[t.basket_ids[name]].copy()
            sign=(-1 if rng.random()<.5 else 1) if count==1 else 2*f['slot']-1
            pos[0]+=rng.uniform(-.003,.003)
            pos[1]+=sign*rng.uniform(.0135,.0156) if name=='red' or count==2 else rng.uniform(-.010,.010)
            pos[2]+=basket['wall_m']+{'pear':1.23,'apple':.94,'orange':1}[f['kind']]*f['radius_m']
            t.data.qpos[f['qadr']:f['qadr']+3]=pos
            t.model.site_pos[f['anchor_id']]=pos
            t.data.eq_active[f['stem_id']]=False
            t.preloaded.add(f['name'])
    mujoco.mj_forward(t.model,t.data)
    return {f['name']:t.data.xpos[f['body_id']].round(6).tolist() for f in t.fruits if f.get('role')!='preload' or f['name'] in t.preloaded}

def collect_cell(index):
    level,layout,basket=CELLS[index]
    name='apple_1' if level=='upper' else 'apple_2'
    cell='_'.join(CELLS[index])
    t=MechArmTwin(JOB/f'station_{level}_{layout}.json',output=JOB/f'model_{index}')
    try:
        for rep in range(5,TARGET//len(CELLS)):
            tag=f'sim_{cell}_{rep:03d}';dest=STAGE/tag
            if (dest/'episode.json').exists():continue
            for attempt in range(150):
                seed=3000000+100000*index+rep*200+attempt
                rng=np.random.default_rng(seed)
                t.reset(seed=seed,randomize=True,basket_contents='empty',show_tool_tag=True)
                positions=vary_scene(t,rng,basket=='prefilled')
                expert=Expert(t,rng,varied=True)
                rec=dict(tag=tag,cell=cell,seed=seed,attempt=attempt,source='simulation',layout=layout,mount=level,baskets=basket)
                try:
                    outcome=expert.episode(name,basket=='prefilled')
                    obs=np.asarray([sample[0][:6] for sample in expert.samples]+[t.joint_degrees])
                    if np.any((obs<t.limits[:,0])|(obs>t.limits[:,1])) or np.max(np.abs(np.diff(obs,axis=0)))>4.3:
                        raise Miss('joint or per-frame motion beyond collection bounds')
                except Miss as error:
                    rec.update(accepted=False,reason=str(error))
                    append_attempt(rec)
                    update('Simulation',f'{cell} · {error}',failed_attempt=True)
                    continue
                rec.update(outcome,accepted=True,initial_fruit_positions_m=positions,expert_speed=expert.speed)
                expert.save(dest,rec)
                append_attempt(rec)
                update('Simulation',f'{tag} · {rec["frames"]} frames',new_cell=cell,preview=tag+'.jpg',caption=cell.replace('_',' · '))
                break
            else:
                raise RuntimeError(f'No success for {tag} in 150 attempts')
    finally:t.close()

if __name__=='__main__':
    if RELEASE!='v2':raise SystemExit('Set NORTHSTAR_PICK_RELEASE=v2 for the expanded collection')
    parser=argparse.ArgumentParser()
    parser.add_argument('--workers',type=int,default=4)
    parser.add_argument('--prepare-only',action='store_true')
    args=parser.parse_args()
    JOB.mkdir(parents=True,exist_ok=True)
    with (JOB/'collection.lock').open('a') as lock:
        try:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit('A collector is already using this release directory.')
        prepare()
        if not args.prepare_only:
            with concurrent.futures.ProcessPoolExecutor(max_workers=args.workers,mp_context=multiprocessing.get_context('spawn')) as pool:
                list(pool.map(collect_cell,range(len(CELLS))))
