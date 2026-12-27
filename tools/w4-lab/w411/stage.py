"""Add an opt-in starter selection mode to the two pinned read-only galleries."""
import json
from pathlib import Path


def install(platform, root, change):
    # The profile grant and the displayed variant must describe the same cards.
    catalog = json.loads((root / 'tools/tavern.json').read_bytes())
    source = json.loads((Path(__file__).parents[1] / 'candidates.json').read_bytes())
    rows = catalog['decks']
    keys = [d['file'].removesuffix('.json') for d in rows]
    if (len(rows) != 78 or set(keys) != set(source['decks'])
            or catalog['categories'][1] != 'Рекомендуемые'
            or sorted(k for k, d in zip(keys, rows) if 2 in d['tags']) != source['legacy']):
        raise ValueError('Starter catalog mismatch')
    factions = [None, 'Nilfgaard', 'Scoiatael', 'Monster', 'NorthernKingdom', 'Skellige']
    for key, row in zip(keys, rows):
        if (row['file'] != key + '.json' or row['count'] != sum(n for _, n in row['cards'])
                or source['decks'][key] != dict(name=row['name'], leader=row['leader'],
                                               cards=row['cards'], faction=factions[row['f']])):
            raise ValueError('Gallery variant mismatch: ' + key)
    if platform == 'windows':
        windows(root / 'windows/Launcher', change)
    else:
        mac(root / 'mac/app', change)


def windows(folder, change):
    change(folder / 'DeckGallery.cs', [
        ('        internal readonly ListBox Cards', '''        internal bool Choosing;
        internal readonly Button SelectStarter = new() {
            Text = "Выбрать эту колоду", Visible = false, Enabled = false,
            FlatStyle = FlatStyle.Flat, BackColor = Amber, ForeColor = Paper };
        internal readonly ListBox Cards'''),
        ('Decks,Variants,Cards]);', 'Decks,Variants,Cards,SelectStarter]);'),
        ('            Cards.Bounds = new(m,top,w/2-m-U(12),h-top-m);', '''            int footer = !Choosing ? 0 : U(55);
            Cards.Bounds = new(m,top,w/2-m-U(12),h-top-m-footer);
            SelectStarter.Bounds = new(m,Cards.Bottom+U(12),Cards.Width,U(43));
            SelectStarter.Font = Face(U(19));''')])
    change(folder / 'DeckBrowser.cs', [
        ('HistoricalDeck(string Name,', 'HistoricalDeck(string File, string Name,'),
        ('DisplayDecks(Library library, bool verify = false)', '''DisplayDecks(Library library, bool verify = false, Form? parent = null,
                              Action<HistoricalDeck,string>? choose = null)'''),
        ('        var factions = dialog.Factions;', '''        HistoricalDeck? currentDeck = null;
        var accept = dialog.SelectStarter;
        if (choose != null)
        {
            dialog.Text = T("Стартовые колоды · Новый профиль", "Starter decks · New profile");
            accept.Text = T("Выбрать эту колоду", "Choose this deck");
            dialog.Choosing = true;
            accept.Visible = true;
            accept.Click += (_,_) =>
            {
                if (currentDeck != null) dialog.DialogResult = DialogResult.OK;
            };
        }
        var factions = dialog.Factions;'''),
        ('            request?.Cancel();', '''            currentDeck = null;
            accept.Enabled = false;
            request?.Cancel();'''),
        ('            dialog.Faction = deck.F;', '''            currentDeck = deck;
            accept.Enabled = choose != null;
            dialog.Faction = deck.F;'''),
        ('if (categories.SelectedIndex == 2)', 'if (choose == null && categories.SelectedIndex == 2)'),
        ('list.SelectedIndex = rows.Count > 1 ? 1 : 0;', 'list.SelectedIndex = choose == null && rows.Count > 1 ? 1 : 0;'),
        ('        categories.Choose(0);\n        factions.Choose(0);', '''        categories.Choose(choose == null ? 0 : 1);
        factions.Choose(0);'''),
        ('            dialog.ShowDialog(this);', '''            if (dialog.ShowDialog(parent ?? this) == DialogResult.OK && currentDeck is { } pick && choose != null)
            {
                var leader = library.Details.GetValueOrDefault(pick.Leader)?.Name ?? library.Names[pick.Leader];
                choose(pick, $"{factions.Items[pick.F]} · {leader} · {pick.Count} карт + лидер");
            }'''),
        ('        dialog.Show();\n        Pin(0);', '''        dialog.Show();
        if (choose != null)
        {
            if (categories.SelectedIndex != 1 || !accept.Enabled || list.SelectedIndex != 0)
                throw new InvalidDataException("Recommended starter");
            categories.Choose(0);
            var keys = new HashSet<string>();
            for (int i = 0; i < groups.Length; i++)
            {
                decks.Choose(i);
                for (int j = 0; j < groups[i].Length; j++)
                {
                    variants.Choose(j);
                    if (currentDeck != groups[i][j] || !accept.Enabled || currentDeck == null ||
                        !keys.Add(currentDeck.File) || !dialog.ClientRectangle.Contains(accept.Bounds))
                        throw new InvalidDataException("Starter variant");
                }
            }
            factions.Choose(5);
            categories.Choose(4);
            if (keys.Count != 78 || currentDeck != null || accept.Enabled)
                throw new InvalidDataException("Empty starter filter");
            dialog.Close();
            return;
        }
        Pin(0);'''),
        ('        DisplayDecks(catalog,verify: true);', '''        DisplayDecks(catalog,verify: true);
        DisplayDecks(catalog,verify: true,choose: (_,_) => throw new InvalidOperationException());''')])


def mac(folder, change):
    change(folder / 'Tavern.swift', [
        ('let name, tip, source, family, change: String', 'let file, name, tip, source, family, change: String')])
    change(folder / 'DeckGallery.swift', [
        ('    override func cancelOperation', '''    override func close() {
        if NSApp.modalWindow === self { NSApp.stopModal(withCode: .cancel) }
        super.close()
    }
    override func cancelOperation'''),
        ('    private let catalog: TavernCatalog', '''    private let accept = TavernButton(frame: .zero)
    private let choosing: Bool
    private(set) var starter: TavernCatalog.Deck?
    private(set) var starterDetail = ""

    @objc private func acceptStarter() {
        if choosing, starter != nil, let window, NSApp.modalWindow === window {
            NSApp.stopModal(withCode: .OK)
        }
    }

    private let catalog: TavernCatalog'''),
        ('init(_ catalog: TavernCatalog, load:', 'init(_ catalog: TavernCatalog, choosing: Bool = false, load:'),
        ('        self.catalog = catalog', '        self.choosing = choosing\n        self.catalog = catalog'),
        ('        addSubview(list)', '''        addSubview(list)
        if choosing {
            categories.selectItem(at: 1)
            accept.title = "Выбрать эту колоду"
            accept.target = self
            accept.action = #selector(acceptStarter)
            accept.primary = true
            accept.isBordered = false
            addSubview(accept)
        }'''),
        ('height: bounds.height-top-m)', '''height: bounds.height-top-m-(choosing ? 55*s : 0))
        if choosing {
            accept.frame = NSRect(x: m, y: list.frame.maxY+12*s, width: list.frame.width, height: 43*s)
            accept.font = face(19*s)
        }'''),
        ('        if groups.isEmpty {', '''        if groups.isEmpty {
            starter = nil
            starterDetail = ""
            accept.isEnabled = false'''),
        ('        let deck = catalog.decks[index]\n        header', r'''        let deck = catalog.decks[index]
        if choosing {
            starter = deck
            let key = String(deck.leader)
            let leader = catalog.details[key]?.name ?? catalog.names[key] ?? key
            starterDetail = "\(factions.itemTitle(at: deck.f)) · \(leader) · \(deck.count) карт + лидер"
            accept.isEnabled = true
        }
        header'''),
        ('if categories.indexOfSelectedItem == 2', 'if !choosing && categories.indexOfSelectedItem == 2'),
        ('showCard(String(deck.cards.first?[0] ?? deck.leader))',
         'showCard(String(choosing ? deck.leader : (deck.cards.first?[0] ?? deck.leader)))'),
        ('    func verifySelection() -> Bool {', '''    func verifyStarters() -> Bool {
        guard choosing, categories.indexOfSelectedItem == 1, accept.isEnabled,
              let first = starter, selected == String(first.leader) else { return false }
        categories.selectItem(at: 0)
        filter()
        var files = Set<String>()
        for (i,group) in groups.enumerated() {
            decks.selectItem(at: i)
            changeFamily()
            for (j,id) in group.enumerated() {
                variants.selectItem(at: j)
                changeDeck()
                guard let starter, starter.file == catalog.decks[id].file, accept.isEnabled,
                      bounds.contains(accept.frame), files.insert(starter.file).inserted else { return false }
            }
        }
        factions.selectItem(at: 5)
        categories.selectItem(at: 4)
        filter()
        return files.count == 78 && starter == nil && !accept.isEnabled
    }

    func verifySelection() -> Bool {''')])
    change(folder / 'main.swift', [
        ('        if role == "voice" {', '''        if role == "voice" {
            let raw = try! Data(contentsOf: launcher.mac.appendingPathComponent("tavern.json"))
            var sample = try! JSONSerialization.jsonObject(with: raw) as! [String:Any]
            sample["details"] = [String:String]()
            let catalog = try! JSONDecoder().decode(TavernCatalog.self, from: JSONSerialization.data(withJSONObject: sample))
            let picker = DeckBrowser(catalog, choosing: true) { _,_ in exit(1) }
            let selection = DeckGalleryWindow(picker, size: NSSize(width: 720, height: 500))
            picker.layoutSubtreeIfNeeded()
            require(picker.verifyStarters(), "All 78 starter variants and empty filter")
            selection.close()
            print("PASS macOS starter gallery")''')])
