"""Embedded in diagnostic_export.py. Never serialize an input object directly."""
import math
import platform as system
import time

COUNTS = (1, 2, 4, 6)
TIERS = ('easy', 'normal', 'hard', 'impossible')
MAX_MATCHES = 20
MAX_RECORD = 2 << 20
SESSION_ID = re.compile(r"[0-9]{13}-[0-9a-f]{8}")
DECISION = re.compile(r"workers (\d{1,2})/(\d{1,2})/(\d{1,2}) (\d{1,7}) ms")
MOVE = re.compile(r"P[12] (?:mulligan|play|target|choose|pass|finish-mulligan|finish-targets|discard|resign|end-turn|cancel)(?: (?:-?[0-9]{1,9}|P[12]|Melee|Ranged|Siege|Deck|Hand|Graveyard|Board|Leader|None|Special|True|False)){0,16}")
METRICS = """started_ms ended_ms workers memory_mib available_mib cpu_count performance_cores
thermal pressure low_power automatic cpu_busy_pct launch_failed replay_failed worker_fallback
partial_decisions decisions measured_ms simulations sim_per_second moves_missing crashes
voice_errors voice_events lan_events progress_events graphics_errors localization_events
profile_sync ru_text ru_voice renderer_id engine_trials log_truncated""".split()


def select_value(value, choices, default="unknown"):
    return value if isinstance(value, str) and value in choices else default


def numbers(row, keys):
    if not isinstance(row, dict):
        return {}
    return {k: row[k] for k in keys if type(row.get(k)) in (int, float)
            and 0 <= row[k] < 10**15 and math.isfinite(row[k])}


def sequence(value, n):
    return value[:n] if type(value) is list else []


def checked_file(root, relative, bound, tail=False):
    """Fixed root, no symlinks, junctions, special files, hard links or unbounded reads."""
    path = root
    for part in Path(relative).parts:
        if part in (".", "..") or Path(part).anchor:
            raise OSError("relative path required")
        path = path / part
        item = safe_stat(path)
    if not stat.S_ISREG(item.st_mode) or item.st_nlink != 1 or (not tail and item.st_size > bound):
        raise OSError("invalid source")
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
                 | getattr(os, "O_BINARY", 0))
    with os.fdopen(fd, 'rb') as f:
        if not os.path.samestat(item, os.fstat(fd)):
            raise OSError("changed source")
        if tail:
            f.seek(max(0, item.st_size - bound))
        return f.read(bound), item


def document(root, relative, bound=MAX_RECORD):
    try:
        value = json.loads(checked_file(root, relative, bound)[0])
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError, RecursionError, OverflowError):
        return {}


def clean_match(row):
    if not isinstance(row, dict):
        return {}
    m = numbers(row, ["seed", "schema", "ai_fallbacks", "finished_ms", "moves_missing"])
    for key, choices in (
        ("kind", ("practice","casual","arena","friend")), ("tier", TIERS),
        ("deal", ("roster","mirror","surprise")), ("starting", ("Top","Bottom","P1","P2")),
        ("end_reason", ("Normal","Forfeit","Resign","Conceded","Timeout","Draw","Disconnect")),
        ("winner", ("P1","P2","Draw","None")), ("human", ("P1","P2")), ("ai", ("P1","P2"))):
        m[key] = select_value(row.get(key), choices)
    stamp = row.get("started")
    if type(stamp) is str and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,9})?(?:Z|[+-]\d\d:\d\d)?", stamp):
        m["started"] = stamp
    m["agent"] = numbers(row.get("agent"), "iterations time_budget_ms extend workers exploration".split())
    m["round_scores"] = [[n for n in sequence(pair,2) if type(n) is int and -99999 <= n <= 99999]
                         for pair in sequence(row.get("round_scores"), 5)]
    m["round_winners"] = [select_value(s, ("P1","P2","Draw")) for s in sequence(row.get("round_winners"),5)]
    for deck in ("p1_deck","p2_deck"):
        d = row.get(deck)
        if isinstance(d, dict):
            m[deck] = numbers(d, ["leader"])
            m[deck]["cards"] = [c for c in sequence(d.get("cards"),100) if type(c) is int and 0<c<10000000]
    m["moves"] = []
    for move in sequence(row.get("moves"), 1024):
        if not isinstance(move,dict) or not isinstance(move.get("move"), str):
            continue
        command = move["move"].partition("#")[0].strip()
        if len(command) <= 160 and MOVE.fullmatch(command):
            m["moves"].append(dict(numbers(move, ["round"]), move=command))
        else:
            m["moves_missing"] = m.get("moves_missing", 0) + 1
    m["ai_decisions"] = []
    for x in sequence(row.get("ai_decisions"),1024):
        if not isinstance(x,dict):
            continue
        d = numbers(x, "Index Round Legal Iterations Unfinished Evaluated Ms Visits Value BestVisits BestMean HiddenFallbacks".split())
        d["Request"] = select_value(x.get("Request"), ("Mulligan","PlayCard","Target","Choice","Choose","SelectTarget","TargetCards","Order","Pass","SelectCard","ChooseCard"))
        d["Work"] = numbers(x.get("Work"), "Simulations Actions ValuePasses ValueMs PriorMs Units".split())
        source = x.get("Source")
        if isinstance(source,str) and DECISION.fullmatch(source):
            d["Source"] = source
        elif isinstance(source,str) and (source.startswith("local:") or "unavailable" in source or "fallback" in source):
            d["Source"] = "fallback"
        m["ai_decisions"].append(d)
    m["paces"] = [numbers(x, "decision search_ms simulations elapsed waited shown".split())
                  for x in sequence(row.get("paces"),1024)]
    return m if m["moves"] or m["ai_decisions"] else {}


def reports_since(root, start, end):
    parent = root
    for name in ('Profiles','History','ByProfile'):
        parent /= name
        if not stat.S_ISDIR(safe_stat(parent).st_mode):
            return
    found = []
    for folder in children(parent):
        if not re.fullmatch(r"\d{1,20}", folder.name):
            continue
        for file in children(folder):
            if not re.fullmatch(r"\d{8}-\d{6}--?\d{1,12}\.json", file.name):
                continue
            try:
                when = safe_stat(file).st_mtime_ns // 1000000
                if start <= when <= end:
                    found.append((when, file.relative_to(root)))
            except OSError:
                continue
    for when, file in sorted(found, reverse=True)[:MAX_MATCHES]:
        row = clean_match(document(root, file, 8 << 20))
        if row:
            row["finished_ms"] = when
            yield row


def add_event(content, source):
    line = content.lower()
    if "replay failed" in line:
        num = re.search(r"replayed move ([0-9]{1,6})\b", line)
        return "event=replay_failed" + (" move="+num[1] if num else "")
    if "workers unavailable" in line:
        return "event=worker_fallback"
    for fragment, label in (("gwentai", "ai"), ("rebornvoice", "voice"), ("w47", "progress"),
                            ("w48", "progress"), ("localization", "localization"), ("dxmt", "dxmt"),
                            ("dxvk", "dxvk"), ("profile_sync", "sync")):
        if fragment in line:
            if any(w in line for w in ("fatal","crash","exception","error","fail","unavailable")):
                return "event="+label+"_error"
            if label == "ai":
                result = re.search(r"search on ([1-6]) worker", line)
                if result:
                    return "event=ai_ready workers="+result[1]
                result = re.search(r"search (\d{1,5}\.\d{1,4}) s", line)
                if result:
                    return "event=ai_search seconds="+result[1]
            return "event="+label


def summarize_matches(meta, matches):
    measured = sims = partial = local = count = 0
    for match in matches:
        for d in match["ai_decisions"]:
            count += 1
            source = d.get("Source", "")
            if source == "fallback":
                local += 1
            workers = DECISION.fullmatch(source)
            if not workers:
                continue
            if int(workers[1]) < meta["workers"]:
                partial += 1
            ms = d.get("Ms", 0)
            n = d["Work"].get("Simulations",d.get("Iterations",0))
            if ms >= 100 and n and d["Request"] == "PlayCard":
                measured += ms
                sims += n
    meta.update(decisions=count, partial_decisions=partial, measured_ms=round(measured),
                simulations=sims, sim_per_second=round(1000*sims/measured) if measured else 0,
                worker_fallback=max(local, meta.get("worker_fallback",0)))


def store_folder(root, platform, create=False):
    path = root
    for piece in ("Cache","BotSessions",platform):
        path /= piece
        if create:
            path.mkdir(mode=0o700, exist_ok=True)
        if not stat.S_ISDIR(safe_stat(path).st_mode):
            raise OSError("invalid folder")
    return path


def recent(folder):
    return sorted((p for p in children(folder) if SESSION_ID.fullmatch(p.stem)
                   and p.suffix == ".json"), reverse=True)


def save_session(root, platform, params):
    # A missing log or a broken diagnostic cache must not invalidate the game.
    meta = numbers(params, METRICS)
    if meta.get("workers") not in COUNTS or not meta.get("started_ms"):
        return
    meta["tier"] = select_value(params.get("tier"), TIERS)
    meta["ended_ms"] = int(1000*time.time())
    meta["cpu_count"] = os.cpu_count() or 1
    try:
        raw, item = checked_file(root, "Game/Client/MelonLoader/Latest.log", 4<<20, True)
        if item.st_mtime_ns//1000000 >= meta["started_ms"]:
            lines = raw.decode("utf8","replace").lower().splitlines()
            for k, words in {
                "worker_fallback": ("workers unavailable",), "replay_failed": ("replay failed",),
                "crashes": ("unhandled exception","fatal error","segmentation fault"),
                "voice_events": ("[rebornvoice]",), "lan_events": ("[reborn_lan",),
                "progress_events": ("w47","w48"), "localization_events": ("localization",),
                "graphics_errors": ("dxmt error","dxvk error","failed to initialize graphics")
            }.items():
                meta[k] = sum(any(w in line for w in words) for line in lines)
            meta["voice_errors"] = sum("rebornvoice" in l and ("error" in l or "unavailable" in l) for l in lines)
            meta["log_truncated"] = int(item.st_size>len(raw))
    except OSError:
        pass
    matches = []
    try:
        remaining = MAX_RECORD - 16384
        for m in reports_since(root, meta["started_ms"], meta["ended_ms"]):
            size = len(json.dumps(m))+2
            if size <= remaining:
                matches.append(m)
                remaining -= size
    except (ValueError,TypeError,OSError,OverflowError):
        pass
    summarize_matches(meta,matches)
    folder = store_folder(root, platform, True)
    target = folder / ("%013d-%s.json" % (meta["started_ms"],uuid4().hex[:8]))
    with tempfile.NamedTemporaryFile(mode="w",dir=folder,delete=False) as f:
        json.dump({"meta":meta,"matches":matches},f)
    Path(f.name).replace(target)
    for old in recent(folder)[10:]:
        old.unlink(missing_ok=True)


def expand_export(archive,root,platform,manifest):
    def write(name,obj):
        archive.writestr(name,json.dumps(obj,ensure_ascii=True,indent=None))
    samples = document(root,"Settings/BotTuning-"+platform+".json",4096)
    rates = []
    for row in sequence(samples.get("Samples",samples.get("samples")),4):
        data = numbers(row, ("Workers","workers","rate","Rate"))
        rates.append({k.lower():v for k,v in data.items()})
    write("Performance/Calibration.json",{"samples":rates})
    info = {"platform":platform,"cpu_count":os.cpu_count(),
            "architecture":select_value(system.machine(),("AMD64","x86_64","arm64","ARM64"))}
    version = system.mac_ver()[0] if platform=="macOS" else system.version()
    if re.fullmatch(r"[0-9.]{1,30}",version):
        info["os_version"] = version
    write("System/Hardware.json",info)
    summary = []
    count = 0
    try:
        folder = store_folder(root,platform)
        for file in recent(folder)[:10]:
            row = document(folder,file.name)
            meta = numbers(row.get("meta"),METRICS)
            if not meta.get("started_ms"):
                continue
            tier = select_value(row["meta"].get("tier"),TIERS)
            meta.update(tier=tier, session=len(summary)+1)
            meta["matches"] = []
            for match in sequence(row.get("matches"), MAX_MATCHES-count):
                sanitized = clean_match(match)
                if sanitized:
                    count += 1
                    name = f"Matches/{count:02d}-{tier}.json"
                    meta["matches"].append(name)
                    write(name,sanitized)
            summary.append(meta)
            write("Sessions/%02d.json"%len(summary),meta)
    except OSError:
        pass
    manifest.update(schema=2, sessions=len(summary), matches=count,
                    policy="allowlisted diagnostic events and anonymized game records")
    write("Summary.json",dict(info,version=manifest["version"],sessions=summary, matches=count))


def adaptive_workers(root, tier, cap, choice):
    """Use actual completed searches for the same tier. Never replace a live worker."""
    try:
        folder = store_folder(root, "macOS")
        rows = []
        for p in recent(folder)[:10]:
            meta = document(folder,p.name).get("meta",{})
            if (isinstance(meta,dict) and meta.get("tier")==tier and meta.get("automatic")==1
                    and meta.get("workers") in COUNTS):
                rows.append(numbers(meta,METRICS))
    except OSError:
        rows = []
    eligible = [r for r in rows if r.get("workers",7)<=cap]
    if not eligible:
        return min(choice,cap,2), 0
    latest = eligible[0]
    n = int(latest["workers"])
    if latest.get("worker_fallback") or latest.get("partial_decisions",0)*4>latest.get("decisions",0):
        return COUNTS[max(0,COUNTS.index(n)-1)], 0
    if latest.get("pressure",1)>1 or latest.get("thermal",0)>=2:
        return min(choice,cap,2), 0
    scores = {}
    for r in eligible:
        if (r.get("measured_ms",0)>=1500 and r.get("sim_per_second",0)>0 and not r.get("low_power")
                and r.get("thermal",0)<2 and r.get("pressure",1)<=1 and not r.get("worker_fallback")
                and r.get("partial_decisions",0)*4<=r.get("decisions",0)):
            scores.setdefault(int(r['workers']),[]).append(r["sim_per_second"])
    if not scores:
        return min(choice,cap,2), 0
    # Compare one higher measured CPU candidate per launch. Use median real throughput.
    from statistics import median
    best = min(scores)
    for count in COUNTS:
        if count>cap or count>choice:
            break
        if count > best and count not in scores:
            return count, len(scores)
        if count in scores and median(scores[count]) > median(scores[best])*1.15:
            best = count
    return min(best,cap,choice),len(scores)


def mac_ticks():
    try:
        import ctypes as c
        lib = c.CDLL("/usr/lib/libSystem.B.dylib")
        ticks = (c.c_uint * 4)()
        length = c.c_uint(4)
        if lib.host_statistics(lib.mach_host_self(),3,ticks,c.byref(length)) == 0:
            return sum(ticks),ticks[2]
    except Exception:
        pass
    return 0,0


def observed_mac_session(storage, args, launch):
    if not storage:
        return launch(args.workers)
    auto,cap,thermal,pressure,power,cores,memory,available = args.machine
    params = dict(started_ms=time.time_ns()//1000000,tier=args.difficulty,workers=args.workers,
                  thermal=thermal,pressure=pressure,low_power=power,automatic=auto,
                  performance_cores=cores,memory_mib=memory,available_mib=available,
                  renderer_id=1 if args.renderer=="dxmt" else 2,ru_text=int(args.ru),
                  ru_voice=int(args.voice_pilot!="disabled"),profile_sync=int(args.profile_sync))
    if auto and cap in COUNTS:
        try:
            params["workers"],params["engine_trials"] = adaptive_workers(storage.root,args.difficulty,cap,args.workers)
        except Exception:
            params["workers"] = min(cap,2)
    before,idle = mac_ticks()
    params["launch_failed"] = 1
    try:
        result = launch(params["workers"])
        params["launch_failed"] = 0
        return result
    finally:
        try:
            end,rest = mac_ticks()
            if end>before and 0<=rest-idle<=end-before:
                params["cpu_busy_pct"] = round(100*(1-(rest-idle)/(end-before)),1)
            save_session(storage.root,"macOS",params)
        except Exception:
            print("diagnostics: session unavailable",flush=True)


def capture_windows(root,data):
    import ctypes as c
    try:
        # MEMORYSTATUSEX has two DWORDs followed by seven ULONGLONGs.
        info = (c.c_uint64*8)()
        info[0] = c.sizeof(info)
        if c.windll.kernel32.GlobalMemoryStatusEx(c.byref(info)):
            data.update(memory_mib=info[1]>>20,available_mib=info[2]>>20)
    except Exception:
        pass
    save_session(root,"Windows",data)
