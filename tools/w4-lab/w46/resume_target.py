def resume_target(root):
    """Read the actual selection after the dialog. No network, account creation or credential changes."""
    uid = active(root)
    config = parse(vault(path_at(root, 'Settings/LAN/Device.v1')))
    name, marker, digest = local(root, uid)
    mode = 'local'
    if marker and marker[0] != config['pin']:
        pass
    elif config['player'] == str(uid) or (marker and registered(root, uid)):
        mode = 'ready'
    elif not marker:
        try:
            starter(uid, digest)
        except ValueError:
            pass
        else:
            mode = 'starter'
    return dict(id=uid, name=name, mode=mode)
