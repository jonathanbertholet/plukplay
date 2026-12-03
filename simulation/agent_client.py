"""Call the local MCP server from this workspace when client tools need a reload."""
import asyncio
import base64
import json
from pathlib import Path
import sys
from mcp import ClientSession,StdioServerParameters
from mcp.client.stdio import stdio_client

async def main():
    root=Path(__file__).resolve().parents[1]
    params=StdioServerParameters(command=sys.executable,args=[str(root/'simulation/mcp_server.py')])
    async with stdio_client(params) as (read,write):
        async with ClientSession(read,write) as session:
            await session.initialize()
            if len(sys.argv)<2 or sys.argv[1]=='list':
                result=await session.list_tools()
                print(json.dumps([{'name':t.name,'description':t.description} for t in result.tools],indent=2));return
            result=await session.call_tool(sys.argv[1],json.loads(sys.argv[2]) if len(sys.argv)>2 else {})
            for block in result.content:
                if block.type=='text': print(block.text)
                elif block.type=='image':
                    target=root/'data/mujoco/agent-view.png';target.parent.mkdir(parents=True,exist_ok=True)
                    target.write_bytes(base64.b64decode(block.data));print(str(target))
            if result.isError: raise SystemExit(1)
if __name__=='__main__': asyncio.run(main())
