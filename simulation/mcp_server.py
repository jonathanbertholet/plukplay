"""STDIO MCP adapter to the active local ElRobot simulator's command queue."""
import base64
import json
from pathlib import Path
from typing import Literal
from urllib.error import HTTPError
from urllib.request import Request,urlopen
from mcp.server.fastmcp import FastMCP,Image

ROOT=Path(__file__).resolve().parents[1]
BASE='http://127.0.0.1:18890'
mcp=FastMCP('northstar-mujoco',instructions=(
    'Controls only the local ElRobot MuJoCo simulation, never a physical arm or Jetson. '
    'Read sim_get_state before changing targets. Joint targets are checked against model limits. '
    'Resetting or repositioning the object changes the simulation. Use bounded sim_step calls '
    'while paused to advance physics. Simulation contacts and motor gains are approximations.'))

def request(path,body=None):
    token_file=ROOT/'data/mujoco/control.token'
    if not token_file.exists(): raise RuntimeError('Start MuJoCo.command in the Northstar project first.')
    req=Request(BASE+path,data=None if body is None else json.dumps(body).encode(),headers={
        'Authorization':'Bearer '+token_file.read_text().strip(),'Content-Type':'application/json'})
    try:
        with urlopen(req,timeout=20) as r: return json.load(r)
    except HTTPError as e: raise RuntimeError(json.load(e).get('error',str(e))) from e
    except OSError as e: raise RuntimeError('Local simulator unavailable. Start MuJoCo.command.') from e

@mcp.tool()
def sim_get_state()->dict:
    """Read simulation time, pause state, measured joint angles, targets, limits and object pose."""
    return request('/state')
@mcp.tool()
def sim_pause(paused:bool=True)->dict:
    """Pause or resume the virtual simulator's physics loop."""
    return request('/command',{'action':'pause','paused':paused})
@mcp.tool()
def sim_set_joint_targets(targets:dict[str,float],units:Literal['degrees','radians']='degrees')->dict:
    """Set virtual targets by rev_motor_01..08 or 1..8, checked against URDF limits."""
    return request('/command',{'action':'targets','targets':targets,'units':units})
@mcp.tool()
def sim_step(steps:int=1)->dict:
    """Advance 1..1000 physics steps while paused, then remain paused."""
    return request('/command',{'action':'step','steps':steps})
@mcp.tool()
def sim_reset()->dict:
    """Reset the virtual arm and object to the initial ready scene and pause."""
    return request('/command',{'action':'reset'})
@mcp.tool()
def sim_set_object_pose(x:float,y:float,z:float)->dict:
    """Reposition the virtual free object in metres and clear its velocity."""
    return request('/command',{'action':'object','position':[x,y,z]})
@mcp.tool()
def sim_set_camera(azimuth:float=125,elevation:float=-25,distance:float=0.85)->dict:
    """Set the virtual viewer's orbit camera; distance is in metres."""
    return request('/command',{'action':'camera','azimuth':azimuth,'elevation':elevation,'distance':distance})
@mcp.tool()
def sim_capture_frame()->Image:
    """Render a PNG of the current virtual scene, without changing simulation state."""
    result=request('/command',{'action':'render'})
    return Image(data=base64.b64decode(result['png_base64']),format='png')
if __name__=='__main__': mcp.run(transport='stdio')
