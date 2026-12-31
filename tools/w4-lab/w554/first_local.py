"""Launcher-owned local W4 account. Never call transfer from in-game HTTP."""
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from uuid import uuid4

import delivery, offline, quests, rewards, solo, store
from profile_contract import parse, require, encode, project
from storage_maintenance import path_at, sync_directory
from unified_profiles import connect, database
from w4_client import Client, now, ZONE
from reports import collect


def path_for(root, uid):
    return path_at(root, f'Profiles/W4/Local/{int(uid)}/account.sqlite3')


def create(root, db, uid, name, choice):
    path = path_for(root,uid)
    path.parent.mkdir(parents=True, mode=0o700, exist_ok=False)
    solo.Local(path).create(uid, name, choice, now())
    db.execute("CREATE TABLE IF NOT EXISTS reborn_solo_v1(uid INTEGER PRIMARY KEY)")
    db.execute("INSERT INTO reborn_solo_v1 VALUES (?)",(uid,))


def pending(root,uid):
    path = database(root,'offline')
    if not path.is_file():
        return False
    with connect(path,read_only=True) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='reborn_solo_v1'").fetchone():
            return False
        if not db.execute('SELECT 1 FROM reborn_solo_v1 WHERE uid=?',(uid,)).fetchone():
            return False
        import profile_sync
        row,mark = profile_sync.local(db,uid)
        require(row)
        if mark:
            return False
    require(path_for(root,uid).is_file())
    return True


def details(account,uid):
    with account.write() as (db,owner,seed,seal):
        require(owner[1]==uid)
        target,remote=db.execute('SELECT target,remote FROM solo').fetchone()
        return seed,seal,target,remote


class LocalGame(Client):
    def __init__(self,game,player):
        from multi_client import local, Queue
        self.game,self.player=game,player
        name,marker,_=local(game,player)
        require(not marker and pending(game,player))
        self.account=solo.Local(path_for(game,player))
        seed,seal,_,_=details(self.account,player)
        require(seed['name']==name and seal is None)
        self.owner=['local',player,seed['origin']]
        self.root=self.account.path.parent
        self.device=Queue(self, path_at(self.game,f'Profiles/W4/Local/{player}/queue.sqlite3'))
        self.name=name

    def guard(self):
        from multi_client import active
        require(active(self.game)==self.player)

    def call(self,action,**kw):
        self.guard()
        if action=='pending':
            return dict(opening=self.account.read()['opening'])
        if action!='sync':
            key=kw.pop('request')
            base=kw.pop('base')
            with self.account.write() as (db,owner,seed,seal):
                old=db.execute('SELECT cmd FROM moves WHERE uid=?',(key,)).fetchone()
                require(old or solo.w4.verified_owner(db,*owner)==base)
            stamp=parse(old[0])['at'] if old else quests.stamp(now())
            try:
                reply=self.account.submit(dict(id=key,action=action,at=stamp,args=kw))
            except ValueError:
                if old: raise
                return dict(request=key,status='rejected')
            return dict(request=key,status='committed',receipt=reply)
        replies=[]
        for c in kw['events']:
            args={k:c[k] for k in delivery.FIELDS[c['action']]}
            replies.append(self.account.submit(dict(id=c['id'],action=c['action'],at=c['at'],args=args)))
        at=now()
        day=rewards.game_day(at,ZONE)
        with self.account.write() as (db,owner,seed,seal):
            last=db.execute('SELECT cmd FROM moves ORDER BY n DESC LIMIT 1').fetchone()
            stamp=parse(last[0])['at'] if last else seed['at']
        if rewards.game_day(solo.utc(stamp),ZONE)!=day:
            self.account.submit(dict(id=str(uuid4()),action='refresh',at=quests.stamp(at),args={}))
        info=self.account.read()
        data=info['data']
        snapshot=dict(data=data,head=[info['revision'],encode(data,self.player)[1]])
        return dict(snapshot=snapshot,collection48=info['preferences'],days=info['calendar'][-8:],
                    crowns=info['crowns'],responses=replies)

    def _install(self,snapshot):
        self.guard()
        with connect(database(self.game,'offline')) as db,db:
            db.execute("BEGIN IMMEDIATE")
            import profile_sync
            row,mark=profile_sync.local(db,self.player)
            require(row and row[0]==self.name and not mark)
            data=parse(row[1])
            data.update(snapshot['data'])
            require(encode(project(data,self.player),self.player)[1]==snapshot['head'][1])
            if parse(row[1])!=data:
                db.execute("UPDATE users SET data=? WHERE id=?",(json.dumps(data),self.player))

    def sync(self):
        self.guard()
        if self.device.path.is_file():
            with self.device._transaction() as (_,state):
                initialized=bool(state)
            if initialized:
                collect(self.game,self.player,self.owner,self.device,now())
        if self.recover() is None:
            self.refresh()
        if collect(self.game,self.player,self.owner,self.device,now()):
            self.refresh()
        view=self.device.view(now())
        require(not view['pending'] and not view['conflicts'])
        return dict(conflicts=0)


def backup(root,uid,account):
    target=path_at(root,f'Backups/FirstSync/{uid}/{uuid4()}/account.sqlite3')
    target.parent.mkdir(parents=True,mode=0o700)
    with store.connection(account.path,read_only=True) as source,closing(sqlite3.connect(target)) as dst:
        source.backup(dst)
        require(dst.execute("PRAGMA integrity_check").fetchone()[0]=='ok')
    sync_directory(target.parent)
    require(solo.Local(target).read()==account.read())


def handoff(root,uid,config,transport,*,cancel=False):
    from multi_client import local
    account=solo.Local(path_for(root,uid))
    seed,seal,target,remote=details(account,uid)
    name,marker,_=local(root,uid)
    require(not marker and name==seed['name'])
    installation=store.uuid_text(config['installation'])
    require(target is None or target==installation)
    def send(mode, **args):
        reply=transport(config,'profile',dict(op='w4.4',profile=None,action='bind',
                        account=str(uid),args=dict(transfer=mode,**args)))
        require(reply['account']==str(uid) and reply['installation']==installation)
        return reply
    if not seal:
        require(not cancel)
        response=send('check',format=solo.FORMAT,nickname=name)
        if response.get('ready') is not True or response.get('format')!=solo.FORMAT:
            raise ValueError('Existing account or incompatible server. Local progress retained.')
        LocalGame(root,uid).sync()
        backup(root,uid,account)
    raw=account.transfer(installation)
    result=send('cancel' if cancel else 'commit',payload=raw.decode('ascii'))
    require(result['digest']==sha256(raw).hexdigest())
    remote=result['profile']
    account.finalize(installation,raw,remote)
    return remote
