using System.Reflection;
using CrimsonUI;
using GwentUnity;
using HarmonyLib;

var mod = Assembly.LoadFrom(Path.GetFullPath(args[0]));
var hooks = mod.GetType("GwentAI.Practice.FirstLogin", true);
AppDomain.CurrentDomain.AssemblyResolve += (_, request) =>
    new AssemblyName(request.Name).Name == "UnityEngine.CoreModule" ? typeof(Program).Assembly : null;
var path = Path.Combine(Path.GetTempPath(), "reborn-first-login-" + Guid.NewGuid().ToString("N"));
Directory.CreateDirectory(path);
try
{
    var request = Path.Combine(path, "nickname");
    Environment.SetEnvironmentVariable("REBORN_FIRST_LOGIN_FILE", null);
    Invoke("Install", new Harmony());
    Require(Harmony.Hooks.Count == 0, "Sign-in hooks are absent from ordinary sessions");
    foreach (var (language, accept) in new[] { ("ru", false), ("en", true), ("ru", true) })
    {
        foreach (var field in new[] { "s_Started", "s_Finished" })
            hooks.GetField(field, BindingFlags.NonPublic | BindingFlags.Static).SetValue(null, false);
        hooks.GetField("s_Popup", BindingFlags.NonPublic | BindingFlags.Static).SetValue(null, null);
        File.Delete(request);
        Harmony.Hooks.Clear();
        UnityEngine.Application.QuitCalled = false;
        Environment.SetEnvironmentVariable("REBORN_FIRST_LOGIN_FILE", request);
        Environment.SetEnvironmentVariable("REBORN_FIRST_LOGIN_LANGUAGE", language);
        Invoke("Install", new Harmony());
        Require(Harmony.Hooks.Count == 4, "All native first-login entry points bind");
        Require(!(bool)Harmony.Hooks["StartLogin"].Prefix.Invoke(null, []), "Local identity is required before login");
        Harmony.Hooks["OnEnterState"].Postfix.Invoke(null, []);
        Invoke("Update");
        var control = GwentUIManager.Instance.PopupManager.Control;
        var title = language == "ru" ? "Добро пожаловать в GWENT" : "Welcome to GWENT";
        Require(control.CurrentPopupData.title == title, "Localised first-login title");
        Require(control.Pair(PopupData.EResult.Accept).Text == (language == "ru" ? "Создать профиль" : "Create profile"),
            "The native confirmation button is explicit");
        foreach (var invalid in new[] { "", "___", "Алиса<", "Jo\u200bn", "Олег\n", new string('A', 41) })
        {
            control.Text = invalid;
            control.Click(PopupData.EResult.Accept);
            Require(!UnityEngine.Application.QuitCalled && !File.Exists(request), "Invalid input stays editable");
        }
        control.Text = "  Ведьмак-42  ";
        control.Click(accept ? PopupData.EResult.Accept : PopupData.EResult.Cancel);
        Require(UnityEngine.Application.QuitCalled, "The onboarding session exits after an explicit result");
        Require(accept ? File.ReadAllText(request) == "Ведьмак-42" : !File.Exists(request), "Only confirmation submits UTF-8");
        Require(!File.Exists(request + ".failed"), "Native hooks completed without errors");
        Require(!File.Exists(request + ".pending"), "A partial request is never published");
    }
}
finally { Directory.Delete(path, true); }
Console.WriteLine("PASS: packaged first-login hooks, no welcome on ordinary sessions, EN/RU controls, validation, cancel and UTF-8 confirmation.");

object Invoke(string name, params object[] values) =>
    hooks.GetMethod(name, BindingFlags.Static | BindingFlags.NonPublic).Invoke(null, values);

static void Require(bool expected, string scenario)
{
    if (!expected) throw new InvalidOperationException(scenario);
}
