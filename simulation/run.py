"""Native Mac MuJoCo viewer. Run with mjpython, never hardware control."""
from __future__ import annotations

import os
from pathlib import Path
import queue
import subprocess
import time

import mujoco
import mujoco.viewer
import numpy as np

from build_scene import DEST, JOINTS, READY, ROOT, build_scene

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
                    if paused:
                        pose_robot()
                        mujoco.mj_forward(model,data)
                    else:
                        mujoco.mj_step(model,data)
                if started-last_sync>=1/60:
                    viewer.sync()
                    viewer.set_texts((mujoco.mjtFontScale.mjFONTSCALE_100,mujoco.mjtGridPos.mjGRID_BOTTOMLEFT,
                                      'ELROBOT / NORTH STAR\n'+('PAUSED: sliders pose the model' if paused else 'PHYSICS RUNNING')+
                                      '\nP: pause/run   R: reset   O/C: jaws   B: ready   N: object',
                                      'SIMULATION ONLY\nApproximate controllers and contacts'))
                    last_sync=started
                delay=model.opt.timestep-(time.monotonic()-started)
                if delay>0:
                    time.sleep(delay)
    finally:
        pid_file.write_text('stopped\n')

if __name__=='__main__':
    try:
        main()
    except KeyboardInterrupt:
        pass
