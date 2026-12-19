using System.Windows;
using Forms = System.Windows.Forms;

namespace Reborn.Panel;

public partial class MainWindow
{
    // Session-local wake-up only. No command arguments or service access via this event.
    const string WakeName=@"Local\RebornServerW1.ControlCenter.Open";
    [STAThread]
    public static int Main()
    {
        using var wake=new EventWaitHandle(false,EventResetMode.AutoReset,WakeName,out bool first);
        if(!first){wake.Set();return 0;}
        var app=new Application();
        var window=new MainWindow();
        var listener=ThreadPool.RegisterWaitForSingleObject(wake,(_,_)=>{
            if(!app.Dispatcher.HasShutdownStarted)app.Dispatcher.BeginInvoke(window.OpenPanel);
        },null,Timeout.Infinite,false);
        app.SessionEnding+=(_,_)=>window.exiting=true;
        try{return app.Run(window);}
        finally{listener.Unregister(null);window.DisposeTray();}
    }

    Forms.NotifyIcon? tray;
    Forms.ContextMenuStrip? trayMenu;
    Forms.ToolStripItem? trayStart, trayRestart, trayStop, trayStopExit;
    bool exiting, notified, prompting;

    void InstallTray()
    {
        try
        {
            trayMenu=new Forms.ContextMenuStrip();
            trayMenu.Items.Add("Открыть панель",null,(_,_)=>OpenPanel());
            trayMenu.Items.Add(new Forms.ToolStripSeparator());
            trayStart=trayMenu.Items.Add("Запустить сервер",null,async (_,_)=>await ManageService("start"));
            trayRestart=trayMenu.Items.Add("Перезапустить сервер…",null,async (_,_)=>await ManageService("restart"));
            trayStop=trayMenu.Items.Add("Остановить сервер…",null,async (_,_)=>await ManageService("stop"));
            trayMenu.Items.Add(new Forms.ToolStripSeparator());
            trayMenu.Items.Add("Выйти из панели",null,(_,_)=>ExitPanel());
            trayStopExit=trayMenu.Items.Add("Остановить сервер и выйти…",null,async (_,_)=>await ManageService("stop",true));
            trayMenu.Opening+=(_,_)=>SyncControls();
            tray=new Forms.NotifyIcon {
                Icon=System.Drawing.Icon.ExtractAssociatedIcon(Environment.ProcessPath!)??System.Drawing.SystemIcons.Application,
                Text="Reborn Server",ContextMenuStrip=trayMenu,Visible=true
            };
            tray.MouseClick+=(_,args)=>{if(args.Button==Forms.MouseButtons.Left)OpenPanel();};
            tray.BalloonTipClicked+=(_,_)=>OpenPanel();
        }
        catch(Exception ex)
        {
            DisposeTray();
            HideWindow.IsEnabled=false;
            TrayInfo.Text="Значок недоступен. Крестик закроет панель, оставив службу работать. "+ex.Message;
        }
    }

    void DisposeTray()
    {
        if(tray!=null)
        {
            tray.Visible=false;
            var icon=tray.Icon;
            tray.Dispose();
            icon?.Dispose();
            tray=null;
        }
        trayMenu?.Dispose();
        trayMenu=null;
    }

    void OpenPanel()
    {
        if(exiting)return;
        if(!IsVisible)Show();
        if(WindowState==WindowState.Minimized)WindowState=WindowState.Normal;
        Activate();
        if(!smoke)_=Refresh();
    }

    void HideClick(object sender,RoutedEventArgs e)=>Hide();
    void ExitClick(object sender,RoutedEventArgs e)=>ExitPanel();
    async void StopExitClick(object sender,RoutedEventArgs e)=>await ManageService("stop",true);

    void ExitPanel()
    {
        if(busy||prompting)return;
        exiting=true;
        Close();
    }

    protected override void OnClosing(System.ComponentModel.CancelEventArgs e)
    {
        base.OnClosing(e);
        if(exiting||tray==null||e.Cancel)return;
        if(CloseToTray.IsChecked!=true&&!busy)return;
        e.Cancel=true;
        Hide();
        if(notified||smoke)return;
        notified=true;
        tray.ShowBalloonTip(3500,"Reborn Server","Панель свёрнута. Для остановки сервера нажмите правой кнопкой на значок.",Forms.ToolTipIcon.Info);
    }

    async Task ManageService(string command,bool exit=false)
    {
        if(busy||prompting||exiting)return;
        if(command!="start")
        {
            OpenPanel();
            prompting=true;
            try
            {
                var question=exit?"Остановить сервер и закрыть панель?":command=="restart"?
                    "Перезапустить сервер?":"Остановить сервер?";
                if(MessageBox.Show(this,question+" Доступ к профилям временно прервётся.",
                    "Reborn Server",MessageBoxButton.YesNo,MessageBoxImage.Warning,MessageBoxResult.No)!=MessageBoxResult.Yes)return;
            }
            finally{prompting=false;}
        }
        if(await Command(command)&&exit&&current?.status=="Stopped")ExitPanel();
        if(Warning.Text.Length>0&&!IsVisible)OpenPanel();
    }
}
