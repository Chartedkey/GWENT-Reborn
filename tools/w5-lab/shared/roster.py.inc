# W5.5.6. A roster is data only. Keep the approved device secret inside the LAN process.
_CASUAL = __CASUAL__
_CASUAL_KEYS = __KEYS__


def _roster_bytes(reply, binding):
    import re
    def check(value):
        if not value:
            raise ValueError("Invalid Casual roster")
    check(type(reply) is dict and set(reply) == {'schema','revision','bots','token'})
    check(type(reply['schema']) is int and reply['schema'] == 1)
    rev, rows = reply['revision'], reply['bots']
    check(type(rev) is int and 0 <= rev <= 2**63-1)
    check(type(rows) is list and len(rows) == len(_CASUAL))
    raw = json.dumps([rev, rows], sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode()
    check(reply['token'] == sha256(raw).hexdigest())
    lines, names, active = [], set(), False
    for (key, faction, allowed), row in zip(_CASUAL, rows):
        check(type(row) is dict and set(row)=={'id','name','tier','faction','enabled','decks','style'})
        check(row['id']==key and row['faction']==faction)
        name, tier, style, on, decks = (row[k] for k in ('name','tier','style','enabled','decks'))
        check(type(name) is str and re.fullmatch(r'[A-Za-zА-Яа-яЁё0-9][A-Za-zА-Яа-яЁё0-9 _-]{0,15}', name))
        check(name == name.strip() and name.casefold() not in names)
        names.add(name.casefold())
        check(tier in ('Easy','Normal','Hard','Impossible') and type(on) is bool)
        check(type(style) is int and 0 <= style <= 7)
        check(type(decks) is list and 0 < len(decks) <= len(allowed))
        check(all(type(d) is str and d in _CASUAL_KEYS and _CASUAL_KEYS.index(d) in allowed for d in decks))
        check(decks == sorted(set(decks)))
        lines.append('\t'.join([key,str(style),name,tier,str(int(on)),','.join(decks)]))
        active |= on
    check(active)
    data = (str(rev)+'\n'+'\n'.join(lines)+'\n').encode('utf-8')
    return ('C1\t'+binding+'\t'+sha256(data).hexdigest()+'\n').encode('ascii')+data


def _roster_binding(state):
    device = state/'Device.v1'
    for path in (state.parent,state,device):
        physical(path)
    if not device.is_file() or not 0 < device.stat().st_size <= 16384:
        raise ValueError("No current device")
    return sha256(device.read_bytes()).hexdigest()


def _sync_roster(state, config):
    try:
        binding = _roster_binding(state)
        dest = state/'Casual.v1'
        physical(dest)
        data = _roster_bytes(request(config, 'bots', {'schema':'1'}), binding)
        if dest.is_file() and dest.stat().st_size==len(data) and dest.read_bytes()==data:
            return True
        temp = state/('Casual-'+secrets.token_hex(12)+'.tmp')
        with temp.open('xb') as f:
            try:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            except BaseException:
                f.close()
                temp.unlink(missing_ok=True)
                raise
        try:
            if _roster_binding(state)!=binding:
                return False
            physical(dest)
            os.replace(temp,dest)
        finally:
            temp.unlink(missing_ok=True)
        return True
    except (OSError,ValueError,TypeError,KeyError,Rejected,CertificateMismatch,http.client.HTTPException,RecursionError):
        # Offline, earlier server or incompatible catalog. Never block profile sync.
        return False


def _forget_roster(state):
    with suppress(ValueError,OSError):
        for path in (state.parent,state,state/'Casual.v1'):
            physical(path)
        (state/'Casual.v1').unlink(missing_ok=True)
