"""Generate an isolated DeviceLink host. Nothing from a running service is copied."""
from pathlib import Path
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import capacity_link
from capacity import rewrite


def stage(root, adapter, server):
    command = capacity_link.stage(root, adapter, server, integration=True)
    worker = Path(command[-1]).with_name('multi_core.py')
    shutil.copyfile(HERE / worker.name, worker)
    command[-1] = str(worker)
    source = root / 'tools/reborn-server'
    # State belongs to this generated test build. The outer temporary directory
    # controls lifetime. Closing stdin must never delete profiles on restart.
    program = source / 'proof-link/Program.cs'
    rewrite(program, program, [
        ('Directory.CreateTempSubdirectory().FullName',
         'Directory.CreateDirectory(Path.Combine(AppContext.BaseDirectory,"W45-TestOnly")).FullName', 1),
        ('Directory.Delete(State,true);', '', 1)])
    link = source / 'windows/DeviceLink.cs'
    rewrite(link, link, [
        ('readonly Dictionary<string,Seen> online=new();', '''readonly Dictionary<string,Seen> online=new();
    readonly Dictionary<string,string> chosenProfiles=new();
    string Active(Device d)=>d.profiles?chosenProfiles.GetValueOrDefault(d.id,d.player):d.player;
    bool Available(Device owner,string uid)=>ValidPlayer(uid)
        && !state.devices.Any(d=>d!=owner&&(Active(d)==uid||d.player==uid))
        && (pending==null||pending.player!=uid)
        && (Active(owner)==uid||!online.Values.Any(s=>s.activity is "playing" or "busy"));''', 1),
        ('var reply=await sync(new {owner.installation,owner.player,body});',
         '''bool multi=Field(body,"op")=="w4.4";
                bool binding=multi&&Field(body,"action")=="bind";
                string target=multi?Field(body,"account"):owner.player;
                lock(gate)
                {
                    Expire();
                    if(binding?!Available(owner,target):Active(owner)!=target){res.StatusCode=422;return;}
                }
                var reply=await sync(new {owner.installation,owner.player,body});''', 1),
        ('if(!reply.GetProperty("ok").GetBoolean()){res.StatusCode=422;return;}',
         '''if(!reply.GetProperty("ok").GetBoolean()){res.StatusCode=422;return;}
                if(binding)
                {
                    lock(gate)
                    {
                        if(!state.devices.Contains(owner)||!Available(owner,target)||
                           Field(reply.GetProperty("result"),"account")!=target){res.StatusCode=422;return;}
                        if(Active(owner)!=target)
                        {
                            chosenProfiles[owner.id]=target;
                            online.Remove(owner.id);session=null;offer=null;
                        }
                    }
                }''', 1),
        ('d.player==player.ToString() && (d.profiles', '(d.profiles', 1),
        ('online.Clear();session=null;offer=null;Cancel();',
         'chosenProfiles.Remove(value);online.Clear();session=null;offer=null;Cancel();', 1),
        ('online.Clear();session=null;offer=null;\n                    }',
         'chosenProfiles.Remove(old.id);online.Clear();session=null;offer=null;\n                    }', 1),
        ('log("Profile transfer "+op);',
         '''if(op=="sync-off"&&chosenProfiles.Remove(value)){online.Remove(value);session=null;offer=null;}
                        log("Profile transfer "+op);''', 1),
        ('state.devices[0].id+state.devices[1].id', '''state.devices[0].id+state.devices[1].id+
        ":"+Active(state.devices[0])+":"+Active(state.devices[1])''', 1),
        ('d=>d.player==Field(body,', 'd=>Active(d)==Field(body,', 2),
        ('first.installation,first.player', 'first.installation,player=Active(first)', 1),
        ('second.installation,second.player', 'second.installation,player=Active(second)', 1),
        ('d.player==selected||d.installation', 'd.player==selected||Active(d)==selected||d.installation', 1),
        ('Field(body,"player")!=device.player', 'Field(body,"player")!=(path=="/v1/check"?device.player:Active(device))', 1)])
    subprocess.run(['dotnet', 'build', str(source / 'proof-link/Test.csproj'), '-c', 'Release',
                    '-o', str(root / 'out'), '--no-restore', '--disable-build-servers'],
                   cwd=root, check=True, timeout=180)
    return command
