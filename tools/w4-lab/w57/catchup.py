"""W5.7. Called under the launcher's profile lock. A status read never sends anything."""
from pathlib import Path
from datetime import datetime, timezone
from profile_contract import parse, require
from storage_maintenance import path_at
from unified_profiles import connect, database
from store import uuid_text
import profile_sync
import offline

def inspect(root):
    data = dict(mode='other',matches=0,commands=0,conflicts=0,goals=0,complete=0,reserve=False)
    chosen = path_at(root,'Profiles/profile.json')
    if not chosen.is_file() or not path_at(root,'Profiles/W4').is_dir():
        return None,None,data
    uid = parse(chosen.read_bytes())['id']
    require(type(uid) is int and uid > 0)
    with connect(database(root,'offline'),read_only=True) as db:
        row,mark=profile_sync.local(db,uid)
        require(row)
        if not mark:
            if db.execute("SELECT 1 FROM sqlite_schema WHERE name='reborn_solo_v1'").fetchone() and db.execute(
                    "SELECT 1 FROM reborn_solo_v1 WHERE uid=?",(uid,)).fetchone():
                path=path_at(root,f'Profiles/W4/Local/{uid}/account.sqlite3')
                with connect(path,read_only=True) as account:
                    if account.execute('SELECT seal FROM solo WHERE id=1').fetchone()[0] is None:
                        data['mode']='solo'
                        if account.execute("SELECT 1 FROM sqlite_schema WHERE name='w562_reward'").fetchone():
                            data['mode']='other'
            return uid,None,data
    owner=[mark[0],uid,uuid_text(mark[1])]
    path=path_at(root,'Profiles/W4/'+owner[2]+'/queue.sqlite3')
    if not path.is_file():
        return uid,None,data
    with connect(path,read_only=True) as db:
        state=parse(db.execute('SELECT payload FROM cache WHERE id=1').fetchone()[0])
    require(state['owner']==owner and state.get('revision')==mark[2])
    events=state['queue']
    require(isinstance(events,list))
    data.update(mode='linked',matches=sum(e['action']=='casual' for e in events),
                commands=len(events),conflicts=len(state['conflicts']))
    # Only update the in-memory copy, never move the actual device clock here.
    _,_,packet=offline.current(state,datetime.now(timezone.utc))
    if packet:
        goals=packet['active']
        data.update(reserve=True,goals=len(goals),complete=sum(g['progress']==g['target'] for g in goals))
    return uid,owner,data

def status(root,expected=None):
    data=dict(mode='unavailable',matches=0,commands=0,conflicts=0)
    try:
        uid,owner,data=inspect(root)
        if expected is None or not owner:
            return dict(data,panel=str(uid) if data['mode'] in ('solo','linked') else '',result='read')
        if str(uid)!=expected:
            return dict(mode='other',matches=0,commands=0,conflicts=0,result='changed')
        if data['conflicts']:
            return dict(data,result='conflict')
        from multi_client import active,registered,local,vault,Session
        require(active(root)==uid and registered(root,uid))
        _,mark,digest=local(root,uid)
        require(mark and [mark[0],uid,mark[1]]==owner and mark[3]==digest)
        config=parse(vault(path_at(root,'Settings/LAN/Device.v1')))
        require(config['pin']==owner[0])
        from reports import after_session
        after_session(path_at(root,f'Profiles/History/ByProfile/{uid}'),uid)
        _,again,data=inspect(root)
        require(again==owner)
        if not data['commands']:
            return dict(data,result='empty')
        client=Session(root,config,uid)
        require(client.owner==owner and client.bound)
        client.sync()
        _,again,data=inspect(root)
        require(again==owner)
        return dict(data,result='conflict' if data['conflicts'] else 'pending' if data['commands'] else 'sent')
    except Exception:
        # Never clear or rewrite an outbox to recover from an error.
        return dict(data,result='retry')

def diagnostic(root):
    try:
        return inspect(root)[2]
    except Exception:
        return {'mode':'unavailable'}
