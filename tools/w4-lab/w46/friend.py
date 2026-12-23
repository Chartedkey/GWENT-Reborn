"""Install W4.9 in the two pinned LAN adapters, including the shared relay."""
def install(lan, change):
    # Capture once, on the host. Both local receipts use the same end instant
    # even if the second client is slow or the server comes back tomorrow.
    change(lan / 'wire.py', [
        ('                session.finish_room(room)', '''                finished_ms = time.time_ns() // 1_000_000
                session.finish_room(room)'''),
        ('dict(p1=room.owner, p2=room.guest,',
         'dict(p1=room.owner, p2=room.guest, finished_ms=finished_ms,')])
    change(lan / 'linked.py', [
        ('                    await self.outbox.queue(pair_id, data, summary)', '''                    saved = await self.outbox.queue(pair_id, data, summary)
                    if not saved:
                        return {'error':'result_pending'}
                    if hasattr(self, 'w4'):
                        self.w4.track(saved)
                elif self.outbox:
                    # Do not let the game discard a receipt before both
                    # GameFinished sends have produced a relay summary.
                    return {'error':'result_pending'}'''),
        ('or set(body)!={', '''or set(body) - {'finished_ms','actor'} != {'''),
        ("        a,b = body['a'],body['b']", """        if 'finished_ms' in body and (type(body['finished_ms']) is not int or
                not 1577836800000 <= body['finished_ms'] < 253402300800000):
            return False
        if 'actor' in body and body['actor'] not in (body['p1'], body['p2']):
            return False
        a,b = body['a'],body['b']"""),
        ('            if not self.valid(record):', """            if 'finished_ms' in summary:
                record['finished_ms'] = summary['finished_ms']
            if 'w4' in self.config:
                # Local spool envelope only. Dispatch authenticates the device and
                # verifies the original pair before it accepts a historical seat.
                record['actor'] = self.config['player']
            if not self.valid(record):"""),
        ('            self.wake.set()', '''            self.wake.set()
            return record'''),
        ('''        physical(self.folder)
        for path in self.folder.glob(self.prefix+'*.json'):''', '''        self.flush_folder(self.folder)
        if 'w4' in self.config and self.pending_root.is_dir():
            for folder in self.pending_root.iterdir():
                if folder == self.folder:
                    continue
                try:
                    if str(UUID(folder.name)) != folder.name:
                        continue
                    physical(folder)
                except ValueError:
                    continue
                if folder.is_dir():
                    self.flush_folder(folder)

    def flush_folder(self, folder):
        physical(folder)
        for path in folder.glob(self.prefix+'*.json'):'''),
        ("                reply = request(self.config,'result',body)", """                actor = body.pop('actor', None)
                if actor is None and folder != self.folder:
                    continue  # Older records must wait for their own account.
                reply = request(dict(self.config, player=actor or self.config.get('player')), 'result', body)""")])
