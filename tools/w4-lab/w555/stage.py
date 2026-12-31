"""Apply W5.5.5 to a staged W5.5.4 client or Reborn Server 0.2.19 tree."""
from pathlib import Path
import shutil
import sys


def edit(path, old, new):
    data = path.read_text(encoding="utf-8")
    if data.count(old) != 1:
        raise ValueError(f"{path}: expected one anchor {old[:64]!r}")
    path.write_text(data.replace(old, new), encoding="utf-8")


def shared(folder):
    shutil.copyfile(Path(__file__).with_name("appearance.py"), folder/"appearance.py")
    path = folder/"delivery.py"
    edit(path, '    if kind == "seen":', '''    if kind == "equip":
        from appearance import choose
        choose(prefs, update)
        return
    if kind == "seen":''')
    edit(path, '"seen", "favourite_card_id", "favourite_faction") and _opening',
         '"seen", "equip", "favourite_card_id", "favourite_faction") and _opening')


def server(root):
    folder = root/"tools/reborn-server/windows/w4"
    shared(folder)
    edit(folder/"first_import.py", "ready=available, format=solo.FORMAT",
         "ready=available, format=solo.FORMAT, appearance_v1=True")
    path = folder/"service_progress.py"
    edit(path, "            data = result.pop('data')",
         "            result['appearance_v1'] = True\n            data = result.pop('data')")
    edit(path, "return dict(profile=profile, account=local, nickname=nickname, installation=installation)",
         "return dict(profile=profile, account=local, nickname=nickname, installation=installation, appearance_v1=True)")


def client(root):
    folder = root/"tools/w45"
    shared(folder)
    path = folder/"first_local.py"
    edit(path, "return dict(snapshot=snapshot,collection48=info['preferences']",
         "return dict(snapshot=snapshot,appearance_v1=True,collection48=info['preferences']")
    edit(path, "        backup(root,uid,account)", """        if not response.get('appearance_v1') and account.read()['preferences'].get('appearance'):
            raise ValueError('Update Reborn Server before transferring this appearance.')
        backup(root,uid,account)""")
    path = folder/"multi_client.py"
    edit(path, "        self.bound = marker is not None",
         "        self.appearance_v1 = selected.get('appearance_v1') is True\n        self.bound = marker is not None")
    edit(path, "        reply = self._send(self.owner[2], action, args)", """        if action == 'sync' and not self.appearance_v1 and any(
                event.get('update', {}).get('kind') == 'equip' for event in args['events']):
            raise OSError('Update Reborn Server before syncing this appearance.')
        reply = self._send(self.owner[2], action, args)""")
    path = folder/"offline.py"
    edit(path, '            state.pop("collection48", None)',
         '            state.pop("appearance_v1", None)\n            state.pop("collection48", None)')
    edit(path, 'data=state["data"], collection48=state.get("collection48")',
         'data=state["data"], appearance_v1=state.get("appearance_v1") is True, collection48=state.get("collection48")')
    path = folder/"w46_runtime.py"
    edit(path, "import w473_daily", "import w473_daily\nimport appearance")
    edit(path, "        def load(player=None):", """        legacy = None

        def outfit():
            nonlocal legacy
            if legacy is None:
                legacy = appearance.legacy_choices(scope.get('VANITY_ITEMS', ()),
                                                    original(uid).get('equipped_vanity'))
            return appearance.selected(self.client.device.view(now()).get('collection48'), legacy)

        self.outfit = outfit

        def load(player=None):""")
    edit(path, "            if method == 'PUT' and rest == 'cards':", """            if method == 'PUT' and re.fullmatch(r'items/[0-9]+', rest):
                return appearance.change(self, int(rest.split('/')[1]), body, self.outfit())
            if method == 'PUT' and rest == 'cards':""")
    edit(path, "                        if rest == 'quests':", """                        if method == 'PUT' and re.fullmatch(r'items/[0-9]+', rest):
                            return routes.do_PUT(handler)
                        if rest == 'quests':""")
    edit(path, "                return super().send_json(obj, status=status)", """                if handler.command == 'GET' and status == 200 and isinstance(obj, dict):
                    if path == f'/users/{uid}' and 'equipped_items' in obj:
                        obj['equipped_items'] = appearance.equipped_rows(uid, outfit())
                    if path == f'/users/{uid}/public' and 'equipped' in obj:
                        obj['equipped'] = appearance.equipped_rows(uid, outfit())
                return super().send_json(obj, status=status)""")
    edit(path, "                    # A full inventory fetch replaces the shop's temporary IDs.",
         "                    items = appearance.inventory(items, outfit())\n                    # A full inventory fetch replaces the shop's temporary IDs.")


if __name__ == "__main__":
    mode, location = sys.argv[1:]
    {"server": server, "client": client}[mode](Path(location))
