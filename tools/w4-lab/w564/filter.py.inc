def keg_event(line, source):
    if source not in ('server', 'runtime', 'session', 'game', 'melonloader', 'latest'):
        return None
    hit = re.fullmatch(r'(?:\[RebornKegGold\] )?\[KegVisual\] (armed|label_only|gold|gold_fx|restored|fallback)', line)
    if hit:
        return 'event=keg visual=' + hit[1]
    hit = re.fullmatch(r'\[KegTest\] (open_premium|open_regular|pending|resume|choice_rejected|open_rejected)', line)
    if hit:
        return 'event=keg action=' + hit[1]
    hit = re.fullmatch(r'\[KegTest\] (offer|saved) count=([57]) animated=([0-7])', line)
    if hit and int(hit[3]) <= int(hit[2]) and (hit[2] == '7') == (hit[1] == 'offer'):
        return f'event=keg action={hit[1]} count={hit[2]} animated={hit[3]}'
    return None


