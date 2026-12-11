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
var diagnostics = path + ".log";
var logger = new TestLogger();
try
{
    var request = Path.Combine(path, "nickname");
    Environment.SetEnvironmentVariable("REBORN_FIRST_LOGIN_FILE", null);
    Invoke("Install", new Harmony(), logger);
    Require(Harmony.Hooks.Count == 0, "Sign-in hooks are absent from ordinary sessions");
    foreach (var (language, accept) in new[] { ("ru", false), ("en", true), ("ru", true) })
    {
        Start(request, language);
        var manager = GwentUIManager.Instance;
        manager.PopupManager = null;
        Invoke("Update");
        manager.PopupManager = new PopupPanel { Alive = false };
        Invoke("Update");
        Require(!UnityEngine.Application.QuitCalled, "A destroyed Unity popup is treated as unavailable");
        manager.PopupManager.Alive = true;
        Invoke("Update");
        var control = new PopupControl();
        manager.PopupManager.m_Control = control;
        Invoke("Update");
        Require(control.CurrentPopupData == null, "A native input control is required before dispatch");
        control.m_InputFieldControl = new InputFieldControl();
        Invoke("Update");
        Require((bool)hooks.GetField("s_Visible", BindingFlags.NonPublic | BindingFlags.Static).GetValue(null),
            "Native visibility is acknowledged after dispatch");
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
    Start(request, "en");
    GwentUIManager.Instance.PopupManager = new PopupPanel
    {
        m_Control = new PopupControl { m_InputFieldControl = new InputFieldControl() },
        Failure = new InvalidOperationException("Native popup construction failed: " + request,
            new MissingMethodException("Client component changed"))
    };
    Invoke("Update");
    Require(UnityEngine.Application.QuitCalled && File.Exists(request + ".failed") && !File.Exists(request),
        "Reflected native exceptions fail closed");
    Directory.Delete(path, true);
    var report = File.ReadAllText(diagnostics);
    Require(report.Contains("stage=wait-input-control") && report.Contains("stage=popup-visible") &&
        report.Contains("stage=submit-popup component=CrimsonUI.PopupPanel.ShowPopupGeneric") &&
        report.Contains("System.Reflection.TargetInvocationException") && report.Contains("System.InvalidOperationException") &&
        report.Contains("Native popup construction failed") && report.Contains("System.MissingMethodException") &&
        report.Contains("PopupPanel.ShowPopupGeneric") && !report.Contains(path), "Permanent redacted diagnostics preserve stages, stack and inner errors");
    Require(logger.Errors.Count == 1 && logger.Errors[0].Contains("System.MissingMethodException") &&
        !logger.Errors[0].Contains(path), "The selected MelonLogger.Error(string) overload also receives critical details");
}
finally
{
    if (Directory.Exists(path)) Directory.Delete(path, true);
    File.Delete(diagnostics);
}
Console.WriteLine("PASS: native readiness, first-login controls, cancellation, reflection error diagnostics and permanent redacted logs.");

void Start(string request, string language)
{
    foreach (var field in new[] { "s_Started", "s_Finished", "s_Visible" })
        hooks.GetField(field, BindingFlags.NonPublic | BindingFlags.Static).SetValue(null, false);
    hooks.GetField("s_Popup", BindingFlags.NonPublic | BindingFlags.Static).SetValue(null, null);
    File.Delete(request);
    Harmony.Hooks.Clear();
    UnityEngine.Application.QuitCalled = false;
    Environment.SetEnvironmentVariable("REBORN_FIRST_LOGIN_FILE", request);
    Environment.SetEnvironmentVariable("REBORN_FIRST_LOGIN_LANGUAGE", language);
    Environment.SetEnvironmentVariable("REBORN_FIRST_LOGIN_DIAGNOSTICS", diagnostics);
    Invoke("Install", new Harmony(), logger);
    Require(Harmony.Hooks.Count == 5, "All native first-login entry points bind");
    Require(!(bool)Harmony.Hooks["StartLogin"].Prefix.Invoke(null, []), "Local identity is required before login");
    Harmony.Hooks["OnEnterState"].Postfix.Invoke(null, []);
}

object Invoke(string name, params object[] values) =>
    hooks.GetMethod(name, BindingFlags.Static | BindingFlags.NonPublic).Invoke(null, values);

static void Require(bool expected, string scenario)
{
    if (!expected) throw new InvalidOperationException(scenario);
}
