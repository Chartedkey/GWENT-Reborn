using System.Reflection;
using System.Runtime.InteropServices;
using System.Runtime.Loader;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;

internal static class Program
{
    [STAThread]
    private static int Main(string[] args)
    {
        var package = Path.GetFullPath(args[0]);
        bool validFixture = args.Length == 3;
        AppContext.SetData("APP_CONTEXT_BASE_DIRECTORY", package + Path.DirectorySeparatorChar);
        AssemblyLoadContext.Default.Resolving += (_, name) =>
        {
            var path = Path.Combine(package, name.Name + ".dll");
            return File.Exists(path) ? AssemblyLoadContext.Default.LoadFromAssemblyPath(path) : null;
        };
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        Application.SetUnhandledExceptionMode(UnhandledExceptionMode.ThrowException);
        var root = Directory.CreateTempSubdirectory("voice-import-");
        try
        {
            var storageType = AssemblyLoadContext.Default.LoadFromAssemblyPath(Path.Combine(package, "Core.dll"))
                .GetType("Reborn.PortableStorage", throwOnError: true)!;
            var storage = Activator.CreateInstance(storageType, root.FullName)!;
            storageType.GetMethod("Initialize")!.Invoke(storage, new object?[] { null, false });
            var formType = AssemblyLoadContext.Default.LoadFromAssemblyPath(Path.Combine(package, "GWENT-Reborn.dll"))
                .GetType("LauncherForm", throwOnError: true)!;
            var manifest = File.ReadAllBytes(Path.Combine(package, "SHA256SUMS"));
            var digest = Convert.ToHexStringLower(SHA256.HashData(manifest));
            File.WriteAllText(Path.Combine(root.FullName, "Core", "active-version"), $"0.3.3-test.27\n{digest}\n");
            string settings = Path.Combine(root.FullName, "Settings", "Launcher.json");
            Directory.CreateDirectory(Path.GetDirectoryName(settings)!);
            File.WriteAllText(settings, """{"Russian":false,"CheckOnStartup":false}""");
            string imported = Path.Combine(root.FullName, "Dependencies", "RebornVoice.C1");
            using var form = (Form)Activator.CreateInstance(formType, storage, false, true)!;
            var table = form.Controls.OfType<TableLayoutPanel>().Single();
            var button = table.Controls.OfType<Button>().Single(control => control.Text == "Card localization");
            var menu = button.ContextMenuStrip ?? throw new Exception("Localization menu is not owned by its button.");
            var voice = menu.Items.OfType<ToolStripMenuItem>().Single(item => item.Text == "Voice pilot…");
            var import = voice.DropDownItems.OfType<ToolStripMenuItem>().Single(item => item.Text == "Import private ZIP…");
            var status = (Label)formType.GetField("status", BindingFlags.Instance | BindingFlags.NonPublic)!.GetValue(form)!;
            Exception? failure = null;
            form.Shown += async (_, _) =>
            {
                try
                {
                    if (!validFixture)
                    {
                        Console.WriteLine("Checking native picker cancellation.");
                        await Pick(null);
                        Require(!Directory.Exists(imported), "Cancel wrote a voice package.");
                        Console.WriteLine("Checking invalid ZIP handling.");
                        await Pick(args[1], reject: true);
                        Require(!Directory.Exists(imported), "Invalid ZIP was imported.");
                    }
                    else
                    {
                        Console.WriteLine("Checking valid ZIP import.");
                        await Pick(args[2]);
                        await WaitFor(() => table.Enabled && Directory.Exists(imported), "Valid ZIP did not import: " + status.Text);
                        Require(Directory.GetFiles(imported).Length == 3, "Imported fixture does not contain its two files and manifest.");
                        Require(status.Text == "Private Voice C.1 package verified and saved.", "Success status was not shown.");
                    }
                    foreach (var (index, persisted) in new[] { (1, 1), (2, 2), (0, 0) })
                    {
                        OpenMenu();
                        voice.DropDownItems[index].PerformClick();
                        await WaitFor(() => !menu.Visible, "Selecting a mode did not close the menu.");
                        using var saved = JsonDocument.Parse(File.ReadAllText(settings));
                        Require(saved.RootElement.GetProperty("VoicePilot").GetInt32() == persisted, "Voice mode was not saved.");
                        OpenMenu();
                        Require(((ToolStripMenuItem)voice.DropDownItems[index]).Checked, "Reopened menu lost its checked mode.");
                        menu.Close();
                    }
                }
                catch (Exception error) { failure = error; }
                finally { form.Close(); }
            };
            Application.Run(form);
            if (failure != null) throw failure;
            Console.WriteLine(validFixture
                ? "PASS: real WinForms menu, native picker, valid fixture import, reopen and all three modes."
                : "PASS: real WinForms menu, native picker, cancellation, invalid ZIP, reopen and all three modes.");
            return 0;

            void OpenMenu()
            {
                table.ScrollControlIntoView(button);
                button.PerformClick();
                Require(menu.Visible && !menu.IsDisposed, "Localization menu did not reopen.");
                voice.ShowDropDown();
            }

            async Task Pick(string? path, bool reject = false)
            {
                OpenMenu();
                import.PerformClick();
                await WaitFor(() => Dialog(form) != 0, "The native import file picker did not open.");
                Require(!menu.Visible && !menu.IsDisposed, "The open picker still overlaps the menu or the menu was disposed.");
                if (path == null)
                    SendKeys.SendWait("{ESC}");
                else
                {
                    Clipboard.SetText(Path.GetFullPath(path));
                    SendKeys.SendWait("%n");
                    SendKeys.SendWait("^a");
                    SendKeys.SendWait("^v");
                    SendKeys.SendWait("{ENTER}");
                }
                if (reject)
                {
                    await WaitFor(() => !table.Enabled && status.Text.StartsWith("Operation failed"), "No handled import error was shown.");
                    await WaitFor(() => Dialog(form) != 0, "No warning dialog appeared.");
                    SendKeys.SendWait("{ENTER}");
                }
                await WaitFor(() => Dialog(form) == 0 && table.Enabled, "The import action did not return to the launcher.");
            }
        }
        finally { root.Delete(recursive: true); }
    }

    private static async Task WaitFor(Func<bool> condition, string message)
    {
        for (int attempt = 0; attempt < 1200; ++attempt)
        {
            if (condition()) return;
            await Task.Delay(50);
        }
        throw new TimeoutException(message);
    }

    private static nint Dialog(Form owner)
    {
        var popup = GetLastActivePopup(owner.Handle);
        var name = new StringBuilder(32);
        return popup != owner.Handle && IsWindowVisible(popup) && GetClassName(popup, name, name.Capacity) != 0
            && name.ToString() == "#32770" ? popup : 0;
    }

    private static void Require(bool condition, string message)
    {
        if (!condition) throw new Exception(message);
    }

    [DllImport("user32.dll")] private static extern nint GetLastActivePopup(nint window);
    [DllImport("user32.dll")] private static extern bool IsWindowVisible(nint window);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    private static extern int GetClassName(nint window, StringBuilder name, int maxLength);
}
