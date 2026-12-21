"""Add an explicit pause and a verified return to the active linked profile."""
from pathlib import Path

HERE = Path(__file__).parent


def fragment(name):
    return (HERE / name).read_text(encoding="utf-8").rstrip() + "\n\n"


def install(platform, root, change):
    tools = root / 'tools'
    change(tools / 'w44_profiles.py', [
        ("    if operation == 'sync':", "    if operation in ('sync', 'resume'):"),
        ("        require(len(args) == 1)\n        sys.path", "        require(len(args) == (0 if operation == 'resume' else 1))\n        sys.path"),
        ("        from multi_client import command as synchronize", """        if operation == 'resume':
            from multi_client import resume_target
            return resume_target(root)
        from multi_client import command as synchronize""")])
    module = tools / 'w45/multi_client.py'
    module.write_text(module.read_text(encoding='utf8') + '\n\n' + fragment('resume_target.py'), encoding='utf8')
    if platform == 'windows':
        folder = root / 'windows/Launcher'
        change(folder / 'Tavern.cs', [
            ('Actions[0].Enabled = free && active && app.lanProcess is null;',
             'Actions[0].Enabled = free && app.packageVerified;')])
        change(folder / 'LanMode.cs', [
            ('        lanProcess = process;', '        linkedSession = action == "linked";\n        lanProcess = process;'),
            ('        lanProcess = null;', '        lanProcess = null;\n        linkedSession = false;'),
            ('            Task.Run(() =>\n            {\n                using (process)',
             '            lanStopped = Task.Run(() =>\n            {\n                using (process)'),
            ('                    if (!process.WaitForExit(6000)) process.Kill(entireProcessTree: true);',
             '''                    if (!process.WaitForExit(6000))
                    {
                        process.Kill(entireProcessTree: true);
                        if (!process.WaitForExit(4000)) throw new TimeoutException();
                    }''')])
        change(folder / 'W44Profiles.cs', [('private async void ManageW44()', 'private async Task ManageW44()')])
        form = folder / 'LauncherForm.cs'
        source = form.read_text(encoding='utf8')
        original = source[source.index('    private async void ManageProfiles()'):source.index('    private async Task<OfflineRuntime.ProfileCatalog?>')]
        edit = source[source.index('    private void ShowProfiles('):source.index('    private void ShowHistory()')]
        assert edit.count('Perform(() =>') == 2
        change(form, [
            (original, fragment('ProfilePause.cs')),
            ('    private async void Perform(Func<string> action)', '''    private async void Perform(Func<string> action) => await PerformAsync(action);

    private async Task PerformAsync(Func<string> action)'''),
            ('if (connection is null) ShowProfiles(catalog);','if (connection is null) await ShowProfiles(catalog);'),
            (edit, edit.replace('private void ShowProfiles(', 'private async Task ShowProfiles(')
                .replace('Perform(() =>', 'await PerformAsync(() =>').replace('ManageW44();','await ManageW44();')
                .replace('_ = EnsureUnifiedProfilesAsync(interactive: true);','await EnsureUnifiedProfilesAsync(interactive: true);'))])
    else:
        main = root / 'mac/app/main.swift'
        source = main.read_text(encoding='utf8')
        original = source[source.index('    @objc private func manageProfiles()'):source.index('    private func readProfiles(')]
        changes = [
            (original, fragment('ProfilePause.swift')),
            ('profiles.isEnabled = !busy && ready && lanProcess == nil', 'profiles.isEnabled = !busy && ready'),
            ('        lanProcess = process\n        lanDesired = true',
             '        linkedSession = linkedName != nil\n        lanProcess = process\n        lanDesired = true'),
            ('        lanProcess = nil\n        lanDeadline', '        lanProcess = nil\n        linkedSession = false\n        lanDeadline')]
        # Keep unrelated background callbacks out of the profile completion path.
        for begin, end in [('    private func ensureUnifiedProfiles(', '    @objc private func manageProfiles()'),
                           ('    private func readProfiles(', '    private func privateIPv4('),
                           ('    private func w44Command<', None)]:
            region = source[source.index(begin):source.index(end) if end else None]
            changes.append((region, region.replace('self.finish(', 'self.finishProfiles(')))
        change(main, changes)
