// Small bootstrapper compiled with the Windows .NET Framework compiler.
// All files needed by the service and UI travel in the embedded payload.
using System;
using System.Collections.Generic;
using System.Security.Cryptography;
using System.Security.AccessControl;
using System.Security.Principal;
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

[assembly:AssemblyFileVersion("0.2.10.0")]
[assembly:AssemblyProduct("Reborn Server")]
class Setup
{
    const string Name="RebornServerW1";
    static Installation Layout;
    static string Home { get { return Layout.Home; } }
    static string Exe { get { return Path.Combine(Home,"RebornServer.exe"); } }
    static string Panel { get { return Path.Combine(Home,"ControlCenter","ControlCenter.exe"); } }
    static string Prefix { get { return Layout.Single ? Path.Combine(Layout.Updates,"App") : Home; } }
    static string Old { get { return Prefix+".previous"; } }
    static string Journal { get { return Prefix+".pending"; } }
    static string VersionFile { get { return Path.Combine(Home,"server-version.txt"); } }

    static void SecureDirectory(string path)
    {
        var admins = new SecurityIdentifier("S-1-5-32-544");
        var security = new DirectorySecurity();
        security.SetOwner(admins);
        security.SetAccessRuleProtection(true,false);
        foreach (var sid in new[]{admins,new SecurityIdentifier("S-1-5-18"),new SecurityIdentifier("S-1-5-11")})
            security.AddAccessRule(new FileSystemAccessRule(sid,
                sid.IsWellKnown(WellKnownSidType.AuthenticatedUserSid) ? FileSystemRights.ReadAndExecute : FileSystemRights.FullControl,
                InheritanceFlags.ContainerInherit|InheritanceFlags.ObjectInherit,PropagationFlags.None,AccessControlType.Allow));
        Directory.CreateDirectory(path,security);
        Layout.VerifyFolder(path);
    }

    static void PrepareRoot()
    {
        if(!Layout.Single)return;
        Layout.CheckVolume();
        if(!Directory.Exists(Layout.Root))
        {
            if(Registered())throw new IOException("Не найден каталог зарегистрированной службы.");
            SecureDirectory(Layout.Root);
            File.WriteAllText(Path.Combine(Layout.Root,Installation.Marker),Name);
        }
        Layout.VerifyRoot();
        SecureDirectory(Layout.Updates);
        if(Directory.Exists(Home))Layout.VerifyFolder(Home);
    }

    static Installation Existing()
    {
        var legacy=Installation.Legacy();
        using(var key=Registry.LocalMachine.OpenSubKey(@"SYSTEM\CurrentControlSet\Services\"+Name))
        {
            if(key!=null)
            {
                var path=key.GetValue("ImagePath") as string;
                if(path!=null&&path.Length>4&&path[0]=='"')
                {
                    var candidate=Installation.FromHome(Path.GetDirectoryName(path.Split('"')[1]));
                    if(String.Equals(path,"\""+Path.Combine(candidate.Home,"RebornServer.exe")+"\" service",
                         StringComparison.OrdinalIgnoreCase))return candidate;
                }
                throw new IOException("Не удалось проверить путь установленной службы.");
            }
        }
        if(Directory.Exists(legacy.Home)||File.Exists(legacy.Home+".pending"))return legacy;
        if(Directory.Exists(legacy.Data))
            throw new IOException("Найдены данные прежней установки W1 без программы. Автоматический перенос отключён.");
        return null;
    }

    static Installation ChooseDrive()
    {
        var drives=new List<DriveInfo>();
        using(var form=new Form {Text="Установка Reborn Server",ClientSize=new Size(540,290),
            FormBorderStyle=FormBorderStyle.FixedDialog,MaximizeBox=false,MinimizeBox=false,
            StartPosition=FormStartPosition.CenterScreen,Font=new Font("Segoe UI",10),
            BackColor=Color.FromArgb(12,18,18),ForeColor=Color.Wheat})
        {
            var title=new Label{Text="Выберите диск для Reborn Server",AutoSize=true,Left=22,Top=18,Font=new Font("Georgia",16)};
            var list=new ComboBox{Left=25,Top=66,Width=485,DropDownStyle=ComboBoxStyle.DropDownList};
            var path=new Label{Left=25,Top=110,Width=490,Height=32,Font=new Font("Segoe UI",11,FontStyle.Bold)};
            var note=new Label{Left=25,Top=148,Width=490,Height=70,Text="Программа, база данных, журналы, резервные копии и обновления будут храниться в этой папке. Служба запускается вместе с Windows."};
            var ok=new Button{Text="Установить",Left=240,Top=227,Width=145,Height=40,DialogResult=DialogResult.OK,BackColor=Color.FromArgb(87,60,26)};
            var cancel=new Button{Text="Отмена",Left=395,Top=227,Width=115,Height=40,DialogResult=DialogResult.Cancel};
            form.Controls.AddRange(new Control[]{title,list,path,note,ok,cancel});
            form.AcceptButton=ok;
            form.CancelButton=cancel;
            foreach(var disk in DriveInfo.GetDrives())
            {
                try
                {
                    if(disk.DriveType!=DriveType.Fixed||!disk.IsReady||disk.DriveFormat!="NTFS")continue;
                    var free=disk.AvailableFreeSpace;
                    list.Items.Add(String.Format("{0}     Свободно {1:N1} ГБ     ·     NTFS",disk.Name,free/1073741824.0));
                    drives.Add(disk);
                }
                catch(IOException){}
                catch(UnauthorizedAccessException){}
            }
            if(drives.Count==0)throw new IOException("Нет доступных локальных дисков NTFS.");
            list.SelectedIndexChanged+=delegate { path.Text=Installation.OnDrive(drives[list.SelectedIndex].Name).Root; };
            list.SelectedIndex=0;
            if(CI)
            {
                string target=Environment.GetEnvironmentVariable("REBORN_CI_VOLUME");
                int index=drives.FindIndex(d=>String.Equals(d.Name,target,StringComparison.OrdinalIgnoreCase));
                if(index<0)throw new IOException("CI volume unavailable");
                form.Shown+=delegate {
                    list.SelectedIndex=index;
                    if(Environment.GetEnvironmentVariable("REBORN_CI_CANCEL")=="1")cancel.PerformClick();
                    else ok.PerformClick();
                };
            }
            if(form.ShowDialog()!=DialogResult.OK)return null;
            var chosen=drives[list.SelectedIndex];
            if(chosen.AvailableFreeSpace<1073741824L)throw new IOException("Для установки нужен 1 ГБ свободного места.");
            var result=Installation.OnDrive(chosen.Name);
            if(!String.Equals(result.Root,path.Text,StringComparison.OrdinalIgnoreCase))throw new IOException("Путь изменился.");
            return result;
        }
    }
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
        var link=Path.Combine(Layout.Single?Layout.Root:Environment.GetFolderPath(Environment.SpecialFolder.CommonPrograms),"Reborn Server.lnk");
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
            if(Directory.Exists(Home))Move(Home,Prefix+".failed-"+Guid.NewGuid().ToString("N"));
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
            Move(path,Prefix+".retired-"+Guid.NewGuid().ToString("N"));
    }
    static void Install(bool update)
    {
        PrepareRoot();
        Check(Home); Check(Old);
        // A hidden tray window still holds the executable and the app directory.
        foreach(var process in Process.GetProcessesByName("ControlCenter"))
        using(process)
        {
            try
            {
                if(String.Equals(process.MainModule.FileName,Panel,StringComparison.OrdinalIgnoreCase))
                    throw new IOException("Панель Reborn Server открыта. Выберите «Выйти из панели» в трее или закройте окно версии 0.2.2. Службу останавливать не нужно.");
            }
            catch(InvalidOperationException){}
            catch(System.ComponentModel.Win32Exception){}
        }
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
        string stage=Prefix+".stage-"+Guid.NewGuid().ToString("N");
        try
        {
            Report("Распаковываем программу и встроенные компоненты…");
            if(Layout.Single)SecureDirectory(stage);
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
                }
                Layout=Existing();
                if(Layout==null)
                {
                    if(update)throw new IOException("Не найдена служба для обновления.");
                    Layout=ChooseDrive();
                    if(Layout==null)return 0;
                }
                else if(!CI&&!update&&MessageBox.Show("Обновить Reborn Server в текущей папке?\n\n"+Layout.Root+
                    "\n\nРаботающая служба будет перезапущена. Папка данных останется прежней.",
                    "Reborn Server",MessageBoxButtons.YesNo,MessageBoxIcon.Question)!=DialogResult.Yes)return 0;
                if(CI)
                {
                    Report=Console.WriteLine;
                    Install(false);
                    return 0;
                }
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
