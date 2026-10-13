"""Twenty-candidate ordinary-memory reference; Dream disabled, Agent unchanged."""
import argparse
import asyncio
from pathlib import Path
import run as pilot
from session import ProceduralSession, save


class NoDreamSession(ProceduralSession):
    async def dream(self, cutoff):
        # No model call, synthesis or ready flag; ordinary memory remains enabled.
        save(self.directory/f'dream-{cutoff:03d}'/'status.json',
             {'status':'disabled_control','cutoff':cutoff,'skills':0})


if __name__ == '__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--task-id',required=True)
    for name in ('task-root','config','output','registration'):
        parser.add_argument('--'+name,type=Path,required=True)
    pilot.ProceduralSession=NoDreamSession
    asyncio.run(pilot.run(parser.parse_args()))
