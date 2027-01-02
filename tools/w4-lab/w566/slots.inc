    # Per-process presentation IDs. Below 2**53, outside ordinary slots,
    # resumed openings, cosmetics and purchase timestamps. Never used as money.
    FIRST_PREMIUM = 4_000_000_000_000_000
    END_PREMIUM = FIRST_PREMIUM + 1_000_000_000

    def reward_rows(self, uid, enabled):
        if not enabled or not isinstance(self.client, Session):
            self.premium_slots.clear()
            return []
        count = self.data()['inventory'].get('900001', 0)
        require(type(count) is int and count >= 0)
        # Bound one inventory response. Additional stock stays on the server.
        count = min(count, 1000)
        del self.premium_slots[count:]
        while len(self.premium_slots) < count:
            require(self.next_premium < self.END_PREMIUM)
            self.premium_slots.append(self.next_premium)
            self.next_premium += 1
        return [dict(id=slot, item_definition=w471_view.keg(), state='New', user_id=int(uid))
                for slot in self.premium_slots]

    def open_keg(self, item):
        if self.FIRST_PREMIUM <= item < self.END_PREMIUM:
            require(isinstance(self.client, Session) and item in self.premium_slots)
            require(self.data()['inventory'].get('900001', 0) > 0)
            pack = self.client.execute('open_premium')
            self.premium_slots.remove(item)
            return pack
