def _keg_trace(event, values=None):
    """Bounded local metadata only. Never let a logging failure affect a receipt."""
    try:
        if values is not None:
            event += ' count=' + str(len(values)) + ' animated=' + str(sum(x % 100 == 1 for x in values))
        print('[KegTest] ' + event, flush=True)
    except Exception:
        pass


