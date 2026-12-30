"""Run with python3 -B in an isolated copy of server-win-v0.2.18. No real data."""
import random, statistics as stats, math, sys, json
from pathlib import Path
w = Path(__file__).resolve().parent / "tools/reborn-server/windows"
sys.path[:0] = [str(x) for x in (w,w/"w4",w.parent,w.parent.parent)]
import progression, quests, economy, kegs, rewards
from profile_contract import encode

def simulate(n, win_pct, idx, strategy="new"):
    start = progression.CANDIDATES[idx%78]
    data=progression._initial(11,start)
    def templates():
        return {c["card_definition"]["card_template_id"] for c in data["cards"]}
    base=templates()
    seen=base.copy()
    streams=[random.Random(f"W55-{n}-{win_pct}-{idx}-{i}") for i in range(4)]
    results, goals, grants, packs=streams
    # Substitute a seeded random stream ONLY in this isolated analysis process.
    quests.SystemRandom=lambda: goals
    opened=purchased=quest_ore=days6=0
    cur={c['currency']['name']:c for c in data['currencies']}
    for day in range(30):
        crowns=0
        q=quests.create(str(day),"00","00","24")
        for _ in range(n):
            won=results.randrange(100)<win_pct
            other=results.randrange(2)
            plan=rewards.preview(data["experience"],crowns,mode="casual",seat="p1",
                score=[2,other] if won else [other,2],winner="p1" if won else "p2",reason="completed")
            for g in rewards.apply(data,plan,grants):
                if 'definition' in g['goods']:
                    seen.add(g['goods']['definition']//100)
            crowns=plan["end"]
            for _,goal in quests.advance(q,"12",won):
                quest_ore+=goal["ore"]
                economy._change(data,"Gold",goal["ore"])
        days6+=int(crowns>=6)
        while cur["Gold"]["amount"]>=economy.KEG_COST:
            economy._apply(data,"buy",{},None,None,11)
            purchased+=1
        while data["inventory"]["1"]:
            data["inventory"]["1"]-=1
            offers=kegs.roll(packs)
            choice=next((j for j,t in enumerate(offers[4:]) if t//100 not in seen),0) if strategy=="new" else 0
            for fid in kegs.awarded(offers,choice):
                economy._add(data,fid)
                seen.add(fid//100)
            opened+=1
    assert templates()==seen
    natural=cur["Scraps"]["amount"]
    cards=len(data['cards'])-len(progression._initial(11,start)['cards'])
    if data["level"]>=economy.MILL_LEVEL:
        try:
            economy._collection(data,'mill_spares',{})
        except ValueError as e:
            if str(e)!="No spare copies": raise
    assert templates()==seen
    if idx<78: encode(data,11)
    return dict(level=data['level'],xp=data['experience'],earned=purchased*100+cur['Gold']['amount'],
        quests=quest_ore,days6=days6,bought=purchased,opened=opened,cards=cards,new=len(seen-base),
        scraps=natural,after_mill=cur['Scraps']['amount'])

def summary(rows):
    def describe(vals):
        vals=sorted(vals)
        return [round(stats.mean(vals),2),vals[math.ceil(.1*len(vals))-1],vals[math.ceil(.9*len(vals))-1]]
    return {k:describe([r[k] for r in rows]) for k in rows[0]}

if __name__=='__main__':
    for pct,strategy,count in [(50,"new",780),(35,"new",234),(65,"new",234),(50,"first",234)]:
        for n in (2,4,6,10):
            rows=[simulate(n,pct,i,strategy) for i in range(count)]
            print(json.dumps(dict(games=n,pct=pct,choice=strategy,N=count,metrics=summary(rows))),flush=True)
