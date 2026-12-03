"""Build a MuJoCo scene from the checked-out ElRobot URDF and STL assets.

Preserves link frames, visuals, joint limits, link masses and jaw mimic ratios.
Inertias are inferred from collision geometry instead of the CAD inertial frames.
Controller gains, contact properties and jaw boxes are simulation approximations.
"""
from __future__ import annotations

import math
import os
from pathlib import Path
import struct
import xml.etree.ElementTree as ET

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
BASE = Path(os.environ.get('EMBODIED_ROOT', str(ROOT.parent))).resolve()
SOURCE = BASE / 'norma-core/hardware/elrobot/simulation'
DEST = ROOT / 'data/mujoco'
JOINTS = [f'rev_motor_{i:02}' for i in range(1, 9)]
READY = [0.0, 0.48, -0.12, -0.05, 0.0, 1.26, 0.0, 0.0]
CONTACT_EXCLUDES = [
    ('Joint_04_v1_1', 'Joint_05_v1_1'),
    ('Gripper_Base_v1_1', 'Gripper_Jaw_02_v1_1'),
    ('Gripper_Base_v1_1', 'Gripper_Jaw_01_v1_1'),
    ('Joint_06_v1_1', 'Gripper_Base_v1_1'),
    ('Gripper_Gear_v1_1', 'Gripper_Jaw_02_v1_1'),
    ('Gripper_Gear_v1_1', 'Gripper_Jaw_01_v1_1'),
]

def vec(text, default='0 0 0'):
    return np.array([float(v) for v in (text or default).split()])

def fmt(values):
    return ' '.join(f'{float(v):.10g}' for v in values)

def rotation(rpy):
    r, p, y = rpy
    cr,sr,cp,sp,cy,sy = math.cos(r),math.sin(r),math.cos(p),math.sin(p),math.cos(y),math.sin(y)
    return np.array([[cy*cp,cy*sp*sr-sy*cr,cy*sp*cr+sy*sr],
                     [sy*cp,sy*sp*sr+cy*cr,sy*sp*cr-cy*sr],[-sp,cp*sr,cp*cr]])

def quat(rpy):
    r,p,y = np.array(rpy)/2
    cr,sr,cp,sp,cy,sy = math.cos(r),math.sin(r),math.cos(p),math.sin(p),math.cos(y),math.sin(y)
    return [cr*cp*cy+sr*sp*sy, sr*cp*cy-cr*sp*sy, cr*sp*cy+sr*cp*sy, cr*cp*sy-sr*sp*cy]

def origin(node):
    o = node.find('origin')
    return (vec(o.get('xyz')),vec(o.get('rpy'))) if o is not None else (np.zeros(3),np.zeros(3))

def mesh_bounds(path, scale):
    content = path.read_bytes()
    count = struct.unpack_from('<I', content, 80)[0] if len(content)>=84 else 0
    if len(content)==84+50*count:
        dtype=np.dtype([('normal','<f4',(3,)),('vertices','<f4',(3,3)),('attribute','<u2')])
        points=np.frombuffer(content, dtype=dtype, count=count, offset=84)['vertices'].reshape(-1,3)
    else:
        points=np.array([[float(x) for x in line.split()[1:]] for line in content.decode().splitlines() if line.strip().startswith('vertex ')])
    points=points*np.asarray(scale)
    return points.min(axis=0),points.max(axis=0)

def build_scene():
    urdf_path=SOURCE/'elrobot_follower.urdf'
    robot=ET.parse(urdf_path).getroot()
    links={l.get('name'):l for l in robot.findall('link')}
    joints=robot.findall('joint')
    children={}
    for j in joints:
        children.setdefault(j.find('parent').get('link'),[]).append(j)
    materials={m.get('name'):m.find('color').get('rgba') for m in robot.findall('material') if m.find('color') is not None}
    root=ET.Element('mujoco',model='ElRobot · North Star practice scene')
    ET.SubElement(root,'compiler',angle='radian',inertiafromgeom='true',balanceinertia='true',
                  boundmass='0.000001',boundinertia='0.00000001',fusestatic='false')
    ET.SubElement(root,'option',timestep='0.002',integrator='implicitfast',gravity='0 0 -9.81',
                  cone='elliptic',iterations='80')
    visual=ET.SubElement(root,'visual')
    ET.SubElement(visual,'headlight',ambient='0.35 0.35 0.4',diffuse='0.7 0.7 0.7',specular='0.2 0.2 0.2')
    ET.SubElement(visual,'global',offwidth='1280',offheight='800')
    ET.SubElement(root,'statistic',center='0.1 0 0.15',extent='0.7')
    default=ET.SubElement(root,'default')
    ET.SubElement(default,'joint',damping='0.08',armature='0.002')
    ET.SubElement(default,'geom',solref='0.01 1',solimp='0.95 0.99 0.001',friction='0.9 0.01 0.001')
    asset=ET.SubElement(root,'asset')
    ET.SubElement(asset,'texture',name='sky',type='skybox',builtin='gradient',rgb1='0.16 0.23 0.34',rgb2='0.03 0.05 0.09',width='512',height='2048')
    ET.SubElement(asset,'texture',name='grid',type='2d',builtin='checker',rgb1='0.16 0.2 0.25',rgb2='0.2 0.25 0.3',width='512',height='512')
    ET.SubElement(asset,'material',name='surface',texture='grid',texrepeat='12 8',reflectance='0.08')
    world=ET.SubElement(root,'worldbody')
    ET.SubElement(world,'light',pos='0 -0.5 1.2',dir='0 0 -1',directional='true',castshadow='true')
    ET.SubElement(world,'light',pos='-0.7 0.4 0.8',dir='1 -0.5 -1',diffuse='0.4 0.5 0.65',castshadow='false')
    ET.SubElement(world,'geom',name='table',type='box',pos='0.12 0 -0.025',size='0.48 0.36 0.025',
                  material='surface',contype='2',conaffinity='13',group='0')
    ET.SubElement(world,'geom',name='target_zone',type='box',pos='0.16 -0.075 0.0006',size='0.035 0.035 0.0005',
                  rgba='0.25 0.85 0.65 0.7',contype='0',conaffinity='0',group='0')
    ET.SubElement(world,'site',name='target_center',pos='0.16 -0.075 0.002',size='0.003',rgba='0.4 1 0.7 1')
    meshes={}
    def mesh_asset(mesh):
        path=(SOURCE/mesh.get('filename')).resolve()
        scale=vec(mesh.get('scale'),'1 1 1')
        key=(str(path),tuple(scale))
        if key not in meshes:
            name=f'mesh_{len(meshes):02}'
            ET.SubElement(asset,'mesh',name=name,file=str(path),scale=fmt(scale))
            meshes[key]=name
        return meshes[key],path,scale

    def make_body(parent,link_name,joint=None):
        link=links[link_name]
        if joint is None:
            pos=np.array([-0.042489,0,0]);rpy=np.array([0,0,-math.pi/2])
        else:
            pos,rpy=origin(joint)
        body=ET.SubElement(parent,'body',name=link_name,pos=fmt(pos),quat=fmt(quat(rpy)))
        if joint is not None and joint.get('type') in ('revolute','continuous','prismatic'):
            limit=joint.find('limit')
            attrs={'name':joint.get('name'),'type':'slide' if joint.get('type')=='prismatic' else 'hinge',
                   'axis':joint.find('axis').get('xyz'),'limited':'true',
                   'range':f'{limit.get("lower")} {limit.get("upper")}',
                   'damping':'0.5' if joint.get('type')=='prismatic' else '0.08'}
            ET.SubElement(body,'joint',**attrs)
        for v in link.findall('visual'):
            mesh=v.find('geometry/mesh')
            if mesh is None: continue
            name,_,_=mesh_asset(mesh)
            pos,rpy=origin(v)
            mat=v.find('material')
            color=materials.get(mat.get('name'),'0.65 0.7 0.78 1') if mat is not None else '0.65 0.7 0.78 1'
            # Dark motor casings stay legible in the native viewer.
            if color.startswith('0.00 0.00 0.00'): color='0.07 0.09 0.12 1'
            ET.SubElement(body,'geom',type='mesh',mesh=name,pos=fmt(pos),quat=fmt(quat(rpy)),
                          rgba=color,contype='0',conaffinity='0',group='2',mass='0')
        collisions=link.findall('collision')
        mass=max(float(link.find('inertial/mass').get('value')),1e-5)
        for c in collisions:
            mesh=c.find('geometry/mesh')
            if mesh is None: continue
            name,path,scale=mesh_asset(mesh)
            pos,rpy=origin(c)
            attrs={'name':f'{link_name}_collision','pos':fmt(pos),'quat':fmt(quat(rpy)),
                   'mass':str(mass/len(collisions)),'rgba':'0.9 0.3 0.2 0.3','group':'3',
                   'contype':'8' if link_name.startswith('ST3215') else '1',
                   'conaffinity':'6' if link_name.startswith('ST3215') else '7'}
            if link_name.startswith('Gripper_Jaw_'):
                low,high=mesh_bounds(path,scale)
                center=(low+high)/2
                attrs.update(type='box',size=fmt(np.maximum((high-low)/2,0.001)),
                             pos=fmt(pos+rotation(rpy)@center),friction='1.2 0.02 0.002',condim='4')
            else:
                attrs.update(type='mesh',mesh=name)
            ET.SubElement(body,'geom',**attrs)
        for child_joint in children.get(link_name,[]):
            make_body(body,child_joint.find('child').get('link'),child_joint)

    make_body(world,'base_link')
    cube=ET.SubElement(world,'body',name='practice_object',pos='0.16 0.06 0.025')
    ET.SubElement(cube,'freejoint',name='object_free')
    ET.SubElement(cube,'geom',name='object',type='box',size='0.015 0.015 0.025',mass='0.035',
                  rgba='1 0.55 0.22 1',contype='4',conaffinity='11',condim='4',group='0')
    contact=ET.SubElement(root,'contact')
    for a,b in CONTACT_EXCLUDES:
        ET.SubElement(contact,'exclude',body1=a,body2=b)
    equality=ET.SubElement(root,'equality')
    for joint in joints:
        mimic=joint.find('mimic')
        if mimic is not None:
            ET.SubElement(equality,'joint',joint1=joint.get('name'),joint2=mimic.get('joint'),
                          polycoef=f'{mimic.get("offset","0")} {mimic.get("multiplier","1")} 0 0 0',solref='0.005 1')
    actuators=ET.SubElement(root,'actuator')
    kp=[100,90,75,60,30,30,20,8]
    kv=[5,4,3,2,1.3,1.3,1,0.3]
    joint_by_name={j.get('name'):j for j in joints}
    for i,name in enumerate(JOINTS):
        limit=joint_by_name[name].find('limit')
        effort=0.25 if i==7 else float(limit.get('effort'))
        ET.SubElement(actuators,'position',name=f'{i+1:02}_'+('gripper_open_to_close' if i==7 else f'arm_joint_{i+1}'),
                      joint=name,kp=str(kp[i]),kv=str(kv[i]),ctrllimited='true',
                      ctrlrange=f'{limit.get("lower")} {limit.get("upper")}',forcelimited='true',forcerange=f'{-effort} {effort}')
    DEST.mkdir(parents=True,exist_ok=True)
    ET.indent(root)
    out=DEST/'elrobot_scene.xml'
    ET.ElementTree(root).write(out,encoding='unicode',xml_declaration=True)
    print(f'ElRobot MuJoCo scene built: {out}',flush=True)
    return out

if __name__=='__main__':
    build_scene()
