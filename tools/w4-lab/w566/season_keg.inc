    def grant_season_keg(self, profile, season, level, slot):
        """Trusted server hook. Call only for an earned, published reward slot.
        The season instance and slot UUIDs must survive edits and retries.
        Never register this method in the player command dispatcher.
        """
        from uuid import uuid5, NAMESPACE_URL
        profile, season, slot = map(uuid_text, (profile, season, slot))
        require(type(level) is int and level > 0)
        award = str(uuid5(NAMESPACE_URL, f'urn:reborn:season-keg:v1:{season}:{level}:{slot}'))
        with self.lab.transaction() as db:
            row = db.execute('SELECT installation_id,local_id FROM profile WHERE id=?', (profile,)).fetchone()
            require(row is not None)
        # Recheck ownership in the ledger transaction. A pending choice raises
        # Conflict. The season engine must retry this same slot after settlement.
        return economy.grant_premium(self.lab, row[0], row[1], profile, award_id=award)

