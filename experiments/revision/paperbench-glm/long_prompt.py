"""Keep the native ZCode argv intact across Linux's per-argument byte limit."""
from pathlib import Path
import os


def transport(command, runtime: Path):
    if '--prompt' not in command:
        return command
    pos=command.index('--prompt')
    text=command[pos+1]
    if len(os.fsencode(text))<128*1024:
        return command
    if command[pos-1]!=str(runtime / 'bin/zcode'):
        raise ValueError('Unexpected agent executable for PaperBench')
    # Preserve the isolation, resource limits, working directory, and every CLI option.
    # The original shell wrapper runs node with zcode.cjs as the entry script.
    pieces=[text[i:i+30000] for i in range(0,len(text),30000)]
    n=len(pieces)
    code=(f'process.argv.splice(3,{n},process.argv.slice(3,{n+3}).join(""));'
          'require("node:module").runMain();')
    return [*command[:pos-1],str(runtime / 'node/bin/node'),'-e',code,'--',str(runtime / 'zcode.cjs'),
            '--prompt',*pieces,*command[pos+2:]]

def install(runtime: Path):
    from rubric_gen.runtime.agents.adapters import ZCodeAdapter
    build=ZCodeAdapter.build_command
    def build_command(self,paths,config,prompt):
        return transport(build(self,paths,config,prompt), runtime)
    ZCodeAdapter.build_command=build_command
