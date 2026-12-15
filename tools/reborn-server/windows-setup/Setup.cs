// Small bootstrapper compiled with the Windows .NET Framework compiler.
// All files needed by the service and UI travel in the embedded payload.
using System;
using System.Collections.Generic;
using System.Security.Cryptography;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.ServiceProcess;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Win32;

[assembly:AssemblyFileVersion("0.2.1.0")]
[assembly:AssemblyProduct("Reborn Server")]
class Setup
{
    const string Name="RebornServerW1";
    static readonly string Home=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles),"Reborn Server W1");
    static readonly string Exe=Path.Combine(Home,"RebornServer.exe");
    static readonly string Panel=Path.Combine(Home,"ControlCenter","ControlCenter.exe");
    static readonly string Old=Home+".previous";
    static readonly string Journal=Home+".pending";
    static readonly string VersionFile=Path.Combine(Home,"server-version.txt");
    static bool CI;
    static Action<string> Report;
    static void Check(string path)
    {
        if(Directory.Exists(path)&&(File.GetAttributes(path)&FileAttributes.ReparsePoint)!=0)
            throw new IOException("Недопустимая ссылка на папку "+path);
    }

    static void Run(string cmd)
    {
        var info=new ProcessStartInfo(Exe,cmd){WorkingDirectory=Home,UseShellExecute=false,
            CreateNoWindow=true,RedirectStandardOutput=true,RedirectStandardError=true,
            StandardOutputEncoding=Encoding.UTF8,StandardErrorEncoding=Encoding.UTF8};
        using(var p=Process.Start(info))
        {
            var output=p.StandardOutput.ReadToEndAsync();
            var errors=p.StandardError.ReadToEndAsync();
            if(!p.WaitForExit(70000)){p.Kill();throw new System.TimeoutException(cmd);}
            if(p.ExitCode!=0)throw new IOException(cmd+" · "+errors.Result);
            if(cmd=="health"&&!output.Result.Contains("ok"))throw new IOException("healthz");
        }
    }
    static bool Registered()
    {
        using(var key=Registry.LocalMachine.OpenSubKey(@"SYSTEM\CurrentControlSet\Services\"+Name))
        {
            if(key==null)return false;
            if(!String.Equals(key.GetValue("ImagePath") as string,"\""+Exe+"\" service",StringComparison.OrdinalIgnoreCase))
                throw new IOException("Неизвестный путь службы. Изменения отменены.");
            return true;
        }
    }
    static bool Running()
    {
        using(var s=new ServiceController(Name))
        {
            if(s.Status==ServiceControllerStatus.Stopped)return false;
            if(s.Status==ServiceControllerStatus.Running)return true;
            throw new IOException("Дождитесь окончания запуска или остановки службы.");
        }
    }
    static void Move(string from,string to)
    {
        for(int i=0;;i++)
        {
            try{Directory.Move(from,to);return;}
            catch(IOException){if(i==15)throw;}
            catch(UnauthorizedAccessException){if(i==15)throw;}
            Thread.Sleep(250);
        }
    }
    static void Shortcut()
    {
        var link=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.CommonPrograms),"Reborn Server.lnk");
        dynamic shell=Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell",true));
        dynamic target=shell.CreateShortcut(link);
        target.TargetPath=Panel;
        target.WorkingDirectory=Path.GetDirectoryName(Panel);
        target.IconLocation=Panel+",0";
        target.Save();
    }

    // Pending journal is next to the binaries, never under the service account's writable data.
    static void Recover()
    {
        if(!File.Exists(Journal))return;
        Report("Возвращаем предыдущую версию…");
        string state=File.ReadAllText(Journal);
        if(state!="running"&&state!="stopped"&&state!="unregistered"&&state!="new")
            throw new IOException("Повреждён журнал установки.");
        if(Registered())
        {
            if(state=="new"||state=="unregistered")Run("uninstall");
            else if(Directory.Exists(Home)&&Running())Run("stop");
        }
        if(Directory.Exists(Old)||state=="new")
        {
            if(Directory.Exists(Home))Move(Home,Home+".failed-"+Guid.NewGuid().ToString("N"));
            if(state!="new")Move(Old,Home);
        }
        if(state=="running"){Run("start");Run("health");}
        File.Delete(Journal);
    }
    // Only expire an older managed binary tree if every path and byte still matches.
    // Preserve original W1 and unknown additions outside the active installation.
    const string Inventory="program-files.sha256";
    static void Scan(string root,string dir,List<string> files)
    {
        foreach(string path in Directory.EnumerateFileSystemEntries(dir))
        {
            var attributes=File.GetAttributes(path);
            if((attributes&FileAttributes.ReparsePoint)!=0)throw new IOException("Unexpected link");
            if((attributes&FileAttributes.Directory)!=0)Scan(root,path,files);
            else if(path!=Path.Combine(root,Inventory))
            {
                using(var sha=SHA256.Create())
                using(var stream=File.OpenRead(path))
                    files.Add(BitConverter.ToString(sha.ComputeHash(stream))+"  "+path.Substring(root.Length+1));
            }
        }
    }
    static string Manifest(string root)
    {
        var files=new List<string>();
        Scan(root,root,files);
        files.Sort(StringComparer.Ordinal);
        return String.Join("\n",files);
    }
    static void Retire(string path)
    {
        string inventory=Path.Combine(path,Inventory);
        if(File.Exists(inventory)&&File.ReadAllText(inventory)==Manifest(path))
            Directory.Delete(path,true);
        else
            Move(path,Home+".retired-"+Guid.NewGuid().ToString("N"));
    }
    static void Install(bool update)
    {
        Check(Home); Check(Old);
        Recover();
        bool existing=Directory.Exists(Home);
        bool registered=Registered();
        if(existing&&(!File.Exists(Exe)||!File.Exists(Path.Combine(Home,"tools","reborn-server","windows","core.py"))))
            throw new IOException("Папка программы занята неизвестной установкой.");
        if((registered||update)&&!existing)throw new IOException("Не найдена установленная служба.");
        if(existing&&File.Exists(VersionFile))
        {
            Version before=Version.Parse(File.ReadAllText(VersionFile).Trim());
            Version after=Version.Parse(FileVersionInfo.GetVersionInfo(Application.ExecutablePath).FileVersion);
            if(before>after||update&&before>=after)throw new IOException("Уже установлена эта или более новая версия.");
        }
        string stage=Home+".stage-"+Guid.NewGuid().ToString("N");
        try
        {
            Report("Распаковываем программу и встроенные компоненты…");
            using(var stream=Assembly.GetExecutingAssembly().GetManifestResourceStream("package.zip"))
            using(var archive=new ZipArchive(stream,ZipArchiveMode.Read))
                archive.ExtractToDirectory(stage);
            foreach(string required in new[]{"RebornServer.exe",@"ControlCenter\ControlCenter.exe",@"python\python.exe",@"tools\reborn-server\windows\core.py","server-version.txt"})
                if(!File.Exists(Path.Combine(stage,required)))throw new IOException("Неполный комплект.");
            File.WriteAllText(Path.Combine(stage,Inventory),Manifest(stage));
            bool running=registered&&Running();
            if(running)
            {
                Report("Проверяем резервную копию…");
                Run("backup");
            }
            if(Directory.Exists(Old))
            {
                if(!File.Exists(Path.Combine(Old,"RebornServer.exe")))throw new IOException("Неизвестная папка предыдущей версии.");
                Retire(Old);
            }
            File.WriteAllText(Journal+".tmp",running?"running":registered?"stopped":existing?"unregistered":"new");
            File.Move(Journal+".tmp",Journal);
            try
            {
                Report("Устанавливаем службу и панель управления…");
                if(running)Run("stop");
                if(existing)Move(Home,Old);
                Move(stage,Home);
                if(!registered)Run("install");
                if(!registered||running)
                {
                    Report("Проверяем доступность ядра и базы данных…");
                    Run("start");
                    Run("health");
                    Run("overview");
                }
                Shortcut();
                File.Delete(Journal);
            }
            catch{Recover();throw;}
        }
        finally{if(Directory.Exists(stage))Directory.Delete(stage,true);}
    }

    [STAThread]
    static int Main(string[] args)
    {
        CI=Environment.GetEnvironmentVariable("GITHUB_ACTIONS")=="true"&&args.Length==1&&args[0]=="--ci";
        bool update=args.Length==2&&args[0]=="--update";
        Application.EnableVisualStyles();
        bool owned;
        using(var mutex=new Mutex(true,@"Global\RebornServerW1.Setup",out owned))
        {
            if(!owned){if(!CI)MessageBox.Show("Установка уже выполняется.");return 2;}
            try
            {
                if(update)
                {
                    try{using(var previous=Process.GetProcessById(int.Parse(args[1])))
                        if(!previous.WaitForExit(20000))throw new IOException("Закройте панель.");}
                    catch(ArgumentException){}
                }
                if(CI)
                {
                    Console.SetOut(new StreamWriter(Console.OpenStandardOutput(),new UTF8Encoding(false)){AutoFlush=true});
                    Console.SetError(new StreamWriter(Console.OpenStandardError(),new UTF8Encoding(false)){AutoFlush=true});
                    Report=Console.WriteLine;
                    Install(false);
                    return 0;
                }
                if(!update&&MessageBox.Show("Установить Reborn Server и панель управления?\n\n"+Home+
                    "\n\nПри обновлении работающая служба будет перезапущена. Данные останутся в ProgramData.",
                    "Reborn Server",MessageBoxButtons.YesNo,MessageBoxIcon.Question)!=DialogResult.Yes)return 0;
                Exception failure=null;
                using(var form=new Form{Text="Reborn Server",ClientSize=new Size(530,136),ControlBox=false,
                    BackColor=Color.FromArgb(12,18,18),ForeColor=Color.Wheat,StartPosition=FormStartPosition.CenterScreen})
                {
                    var label=new Label{Dock=DockStyle.Fill,Font=new Font("Segoe UI",12),TextAlign=ContentAlignment.MiddleCenter};
                    form.Controls.Add(label);
                    form.Controls.Add(new ProgressBar{Dock=DockStyle.Bottom,Style=ProgressBarStyle.Marquee});
                    Report=s=>form.Invoke(new Action(()=>label.Text=s));
                    form.Shown+=async delegate {
                        try{await Task.Run(()=>Install(update));}
                        catch(Exception ex){failure=ex;}
                        form.Close();
                    };
                    Application.Run(form);
                }
                if(failure!=null)throw failure;
                Process.Start(new ProcessStartInfo(Panel){WorkingDirectory=Path.GetDirectoryName(Panel)});
                return 0;
            }
            catch(Exception ex)
            {
                if(CI)Console.Error.WriteLine(ex);
                else MessageBox.Show(ex.Message+"\nПовторно запустите установщик после устранения причины.","Ошибка установки Reborn Server");
                return 1;
            }
        }
    }
}
