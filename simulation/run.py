"""Native Mac MuJoCo viewer. Run with mjpython, never hardware control."""
from __future__ import annotations

import os
import base64
import io
from pathlib import Path
import queue
import subprocess
import time

import mujoco
import mujoco.viewer
import numpy as np

from build_scene import DEST, JOINTS, READY, ROOT, build_scene
from control import ControlBridge

def main():
    DEST.mkdir(parents=True,exist_ok=True)
    pid_file=DEST/'viewer.pid'
    if pid_file.exists() and pid_file.read_text().strip().isdigit():
        old=int(pid_file.read_text().strip())
        check=subprocess.run(['/bin/ps','-p',str(old),'-o','command='],capture_output=True,text=True)
        if str(Path(__file__).resolve()) in check.stdout:
            raise SystemExit('This ElRobot simulator is already running. Use its window or close it first.')
    scene=build_scene()
    # Compiling the scene is part of startup, not a separate verification run.
    model=mujoco.MjModel.from_xml_path(str(scene))
    data=mujoco.MjData(model)
    ids=[mujoco.mj_name2id(model,mujoco.mjtObj.mjOBJ_JOINT,name) for name in JOINTS]
    qadr=[int(model.jnt_qposadr[j]) for j in ids]
    vadr=[int(model.jnt_dofadr[j]) for j in ids]
    jaw_ids=[mujoco.mj_name2id(model,mujoco.mjtObj.mjOBJ_JOINT,f'rev_motor_08_{i}') for i in (1,2)]
    jaw_qadr=[int(model.jnt_qposadr[j]) for j in jaw_ids]
    object_id=mujoco.mj_name2id(model,mujoco.mjtObj.mjOBJ_JOINT,'object_free')
    object_qadr=int(model.jnt_qposadr[object_id])
    object_vadr=int(model.jnt_dofadr[object_id])
    keys=queue.SimpleQueue()
    paused=True
    bridge=ControlBridge(DEST)
    renderer=None

    def pose_robot():
        data.qpos[qadr]=data.ctrl[:8]
        data.qvel[vadr]=0
        data.qpos[jaw_qadr]=[-0.0115*data.ctrl[7],0.0115*data.ctrl[7]]

    def reset():
        mujoco.mj_resetData(model,data)
        data.ctrl[:]=np.asarray(READY)
        pose_robot()
        mujoco.mj_forward(model,data)

    reset()
    posed_targets=data.ctrl.copy()

    def snapshot():
        return {'simulation_only':True,'status':'running','paused':paused,'time_seconds':float(data.time),
                'joints':{name:{'angle_degrees':float(np.degrees(data.qpos[qadr[i]])),
                                'target_degrees':float(np.degrees(data.ctrl[i])),
                                'limits_degrees':np.degrees(model.actuator_ctrlrange[i]).tolist()}
                          for i,name in enumerate(JOINTS)},
                'object_position_m':data.qpos[object_qadr:object_qadr+3].tolist(),
                'contact_count':int(data.ncon)}

    bridge.publish(snapshot())
    pid_file.write_text(str(os.getpid())+'\n')
    print('\nELROBOT IN MUJOCO\n'
          'The native 3D window starts paused. Open Control on the right for 8 joint sliders.\n'
          'P or Space: pause/run physics | R: reset scene | B: ready pose | H: upright pose\n'
          'O: open jaws | C: close jaws | N: reset object\n'
          'Mouse drag: orbit | scroll: zoom | close the window to stop.\n'
          'This process has no connection to a physical robot.\n',flush=True)
    try:
        with mujoco.viewer.launch_passive(model,data,key_callback=keys.put,
                                         show_left_ui=True,show_right_ui=True) as viewer:
            with viewer.lock():
                viewer.cam.lookat[:]=[0.10,0,0.12]
                viewer.cam.distance=0.85
                viewer.cam.azimuth=125
                viewer.cam.elevation=-25
                viewer.opt.geomgroup[3]=0
            last_sync=0.0
            print('MuJoCo viewer opened with the ElRobot scene.',flush=True)
            while viewer.is_running():
                started=time.monotonic()
                with viewer.lock():
                    while not keys.empty():
                        code=keys.get()
                        char=chr(code).upper() if 0<=code<=0x10ffff else ''
                        if char in ('P',' '):
                            paused=not paused
                            if paused: posed_targets=data.ctrl.copy()
                        elif char=='R':
                            reset();paused=True
                        elif char=='B':
                            data.ctrl[:]=np.asarray(READY)
                        elif char=='H':
                            data.ctrl[:]=0
                        elif char=='O':
                            data.ctrl[7]=0
                        elif char=='C':
                            data.ctrl[7]=model.actuator_ctrlrange[7,1]
                        elif char=='N':
                            data.qpos[object_qadr:object_qadr+7]=[.16,.06,.025,1,0,0,0]
                            data.qvel[object_vadr:object_vadr+6]=0
                    while not bridge.pending.empty():
                        item=bridge.pending.get()
                        try:
                            if item['cancelled'] or time.monotonic()>item['deadline']:
                                raise ValueError('Command expired before execution')
                            body=item['body'];action=body.get('action')
                            if action=='pause':
                                if not isinstance(body.get('paused'),bool): raise ValueError('paused must be a boolean')
                                paused=body['paused']
                                if paused: posed_targets=data.ctrl.copy()
                            elif action=='targets':
                                targets=body.get('targets')
                                if not isinstance(targets,dict) or not targets: raise ValueError('Provide joint targets')
                                units=body.get('units','degrees')
                                if units not in ('degrees','radians'): raise ValueError('Invalid units')
                                updated=data.ctrl.copy()
                                for name,value in targets.items():
                                    joint=f'rev_motor_{int(name):02}' if str(name).isdigit() else name
                                    if joint not in JOINTS: raise ValueError(f'Unknown joint: {name}')
                                    i=JOINTS.index(joint);angle=float(value)
                                    if units=='degrees': angle=float(np.radians(angle))
                                    low,high=model.actuator_ctrlrange[i]
                                    if not np.isfinite(angle) or not low<=angle<=high: raise ValueError(f'{joint} target exceeds its model limits')
                                    updated[i]=angle
                                data.ctrl[:]=updated
                                if paused: pose_robot();mujoco.mj_forward(model,data)
                                posed_targets=data.ctrl.copy()
                            elif action=='step':
                                steps=body.get('steps',1)
                                if isinstance(steps,bool) or not isinstance(steps,int) or not 1<=steps<=1000: raise ValueError('steps must be 1..1000')
                                if not paused: raise ValueError('Pause physics before stepping')
                                mujoco.mj_step(model,data,nstep=steps)
                                mujoco.mj_forward(model,data)
                                posed_targets=data.ctrl.copy()
                            elif action=='reset':
                                reset();paused=True;posed_targets=data.ctrl.copy()
                            elif action=='object':
                                position=np.asarray(body.get('position'),dtype=float)
                                if position.shape!=(3,) or not np.isfinite(position).all(): raise ValueError('Provide finite x,y,z coordinates')
                                if not (-.3<=position[0]<=.55 and -.3<=position[1]<=.3 and .015<=position[2]<=.5): raise ValueError('Object is outside the scene bounds')
                                data.qpos[object_qadr:object_qadr+7]=[*position,1,0,0,0]
                                data.qvel[object_vadr:object_vadr+6]=0
                                mujoco.mj_forward(model,data)
                            elif action=='camera':
                                az,el,dist=[float(body[k]) for k in ('azimuth','elevation','distance')]
                                if not all(np.isfinite(v) for v in (az,el,dist)) or not (-89<=el<=0 and .2<=dist<=3): raise ValueError('Invalid camera settings')
                                viewer.cam.azimuth=az;viewer.cam.elevation=el;viewer.cam.distance=dist
                            elif action=='render':
                                from PIL import Image
                                if renderer is None: renderer=mujoco.Renderer(model,height=480,width=720)
                                renderer.update_scene(data,camera=viewer.cam)
                                output=io.BytesIO();Image.fromarray(renderer.render()).save(output,format='PNG')
                                item['result']={'simulation_only':True,'png_base64':base64.b64encode(output.getvalue()).decode()}
                            else: raise ValueError('Unknown simulator command')
                            if item['result'] is None: item['result']=snapshot()
                        except Exception as e:
                            item['result']={'error':str(e),'simulation_only':True}
                        finally: item['done'].set()
                    if paused:
                        if not np.array_equal(data.ctrl,posed_targets):
                            pose_robot();mujoco.mj_forward(model,data);posed_targets=data.ctrl.copy()
                    else:
                        mujoco.mj_step(model,data)
                if started-last_sync>=1/60:
                    viewer.sync()
                    viewer.set_texts((mujoco.mjtFontScale.mjFONTSCALE_100,mujoco.mjtGridPos.mjGRID_BOTTOMLEFT,
                                      'ELROBOT / NORTH STAR\n'+('PAUSED: sliders pose the model' if paused else 'PHYSICS RUNNING')+
                                      '\nP: pause/run   R: reset   O/C: jaws   B: ready   N: object',
                                      'SIMULATION ONLY\nApproximate controllers and contacts'))
                    last_sync=started
                    bridge.publish(snapshot())
                delay=(1/60 if paused else model.opt.timestep)-(time.monotonic()-started)
                if delay>0:
                    time.sleep(delay)
    finally:
        bridge.close()
        if renderer is not None: renderer.close()
        pid_file.write_text('stopped\n')

if __name__=='__main__':
    try:
        main()
    except KeyboardInterrupt:
        pass
