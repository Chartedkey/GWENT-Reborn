"""First installation only. A missing key in an older settings file must not opt in."""
def install(platform, root, change):
    if platform == "windows":
        change(root / "windows/Launcher/LauncherForm.cs", [
            ('            var saved = JsonSerializer.Deserialize<Preferences>(File.ReadAllText(PreferencesPath)) ?? new();',
             '''            if (!File.Exists(PreferencesPath))
                return new Preferences(Workers: 4, Speed: SearchSpeed.Automatic, IndividualCasual: true);
            var saved = JsonSerializer.Deserialize<Preferences>(File.ReadAllText(PreferencesPath)) ?? new();'''),
            ('            File.WriteAllText(path, """\n                {"Russian":true',
             '''            using (var fresh = new LauncherForm(storage))
            {
                if (fresh.preferences is not { Workers: 4, Speed: SearchSpeed.Automatic, IndividualCasual: true })
                    throw new InvalidDataException("Unexpected first launch settings.");
            }
            File.WriteAllText(path, """
                {"Russian":true'''),
            ('if (legacy.difficulty.SelectedIndex != 2 ||','if (legacy.preferences.IndividualCasual || legacy.difficulty.SelectedIndex != 2 ||'),
            ('if (reloaded.difficulty.SelectedIndex != 2 ||','if (reloaded.preferences.IndividualCasual || reloaded.difficulty.SelectedIndex != 2 ||')])
        change(root / "windows/Launcher/Tavern.cs", [
            ('copies[i].SelectedIndex = new[] { 1, 4, 6, 0 }[i];',
             'copies[i].SelectedIndex = new[] { 4, 2, 6, 0 }[i];')])
    else:
        change(root / "mac/app/main.swift", [
            ('zip(botChoices, [2,4,6,0])', 'zip(botChoices, [4,2,6,0])'),
            ('} catch let error as CocoaError where error.code == .fileReadNoSuchFile { }\n        }\n    }\n\n    func object(forKey',
             '''} catch let error as CocoaError where error.code == .fileReadNoSuchFile {
                values = ["workerMode": 4, "speed": "auto", "individualCasual": true]
            }
        }
    }

    func object(forKey'''),
            ('    var before = try LauncherSettings(file)',
             '''    let fresh = try LauncherSettings(file)
    guard GameOptions.workerModes[GameOptions.workerIndex(fresh)] == 4,
          fresh.string(forKey: "speed") == "auto",
          fresh.object(forKey: "individualCasual") as? Bool == true else { exit(1) }
    try Data("{}".utf8).write(to: file)
    var before = try LauncherSettings(file)
    guard before.object(forKey: "individualCasual") == nil else { exit(1) }''')])
