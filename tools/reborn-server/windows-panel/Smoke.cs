using System.IO;
using System.Windows;
using System.Windows.Media;
using System.Windows.Media.Imaging;

namespace Reborn.Panel;

public partial class MainWindow
{
    // Only on an isolated CI machine with a Synthetic installation.
    async Task Smoke()
    {
        var output=Path.Combine(Environment.GetEnvironmentVariable("RUNNER_TEMP")!,"panel-proof");
        try
        {
            if(!File.Exists(Path.Combine(output,"synthetic-only")))throw new IOException("Test fixture required");
            await UpdateChecks.Run();
            var visual=(FrameworkElement)Content;
            void Capture(string name)
            {
                UpdateLayout();
                if(name!="compact")Check(visual.ActualWidth==1640&&Cards.Columns==4&&Banners.Visibility==Visibility.Visible,"wide layout");
                var image=new RenderTargetBitmap((int)visual.ActualWidth,(int)visual.ActualHeight,96,96,PixelFormats.Pbgra32);
                image.Render(visual);
                var png=new PngBitmapEncoder();
                png.Frames.Add(BitmapFrame.Create(image));
                using var file=File.Create(Path.Combine(output,name+".png"));
                png.Save(file);
            }
            void Check(bool condition,string step)
            {
                if(!condition)throw new IOException(step+" · "+Warning.Text);
            }
            Check(running&&Count.Content.ToString()=="2"&&Stats.Text.Contains("200"),"overview");
            Width=1024;
            Height=740;
            await Dispatcher.InvokeAsync(()=>{},System.Windows.Threading.DispatcherPriority.ApplicationIdle);
            Capture("compact");
            // SCM runners expose a small virtual monitor. Give the real visual tree
            // its desktop layout dimensions independently of the host window clamp.
            Content=null;
            visual.Width=1640;
            visual.Height=1000;
            Content=new System.Windows.Controls.Viewbox{Child=visual};
            await Refresh(true);
            await Dispatcher.InvokeAsync(()=>{},System.Windows.Threading.DispatcherPriority.ApplicationIdle);
            Capture("overview");
            Page(true);
            await Refresh(true);
            Search.Text="тест";
            Check(Players.Items.Count==1&&Info.Text.Contains(long.MaxValue.ToString()),"search");
            Search.Text="";
            Check(Players.Items.Count==2,"list");
            Capture("profiles");
            showingHistory=true;
            await RenderDetails();
            Check(Info.Text.Contains("Согласован"),"history");
            Capture("history");
            Page(false);
            await Command("restart");
            Check(running&&Warning.Text=="","restart");
            await Command("stop");
            Check(!running&&Toggle.IsEnabled&&Warning.Text=="","stop");
            await Command("start");
            Check(running&&Count.Content.ToString()=="2"&&Warning.Text=="","start");
            Application.Current.Shutdown(0);
        }
        catch(Exception error)
        {
            File.WriteAllText(Path.Combine(output,"failure.txt"),error.ToString());
            Application.Current.Shutdown(1);
        }
    }
}
