using System.Runtime.InteropServices;

internal sealed partial class LauncherForm
{
    private static readonly Color Ink = Color.FromArgb(7, 17, 15);
    private static readonly Color Paper = Color.FromArgb(255, 239, 205);
    private static readonly Color Brass = Color.FromArgb(216, 163, 76);
    private static readonly Color Amber = Color.FromArgb(99, 51, 10);

    [DllImport("dwmapi.dll")]
    private static extern int DwmSetWindowAttribute(IntPtr hwnd, int attribute, ref int value, int size);

    private static void DarkTitle(Form window)
    {
        if (!OperatingSystem.IsWindowsVersionAtLeast(10,0,17763) || SystemInformation.HighContrast) return;
        int enabled = 1;
        if (DwmSetWindowAttribute(window.Handle, 20, ref enabled, sizeof(int)) != 0)
            DwmSetWindowAttribute(window.Handle, 19, ref enabled, sizeof(int));
    }

    private static void Decorate(Control root)
    {
        if (SystemInformation.HighContrast) return;
        foreach (Control item in root.Controls)
        {
            switch (item)
            {
                case Button button:
                    button.FlatStyle = FlatStyle.Flat;
                    button.FlatAppearance.BorderColor = Brass;
                    button.FlatAppearance.MouseOverBackColor = Amber;
                    button.BackColor = Color.FromArgb(22, 27, 24);
                    button.ForeColor = Paper;
                    break;
                case ComboBox combo:
                    combo.FlatStyle = FlatStyle.Flat;
                    combo.BackColor = Color.FromArgb(29, 35, 31);
                    combo.ForeColor = Paper;
                    break;
                case TextBoxBase field:
                    field.BackColor = Color.FromArgb(29, 35, 31);
                    field.ForeColor = Paper;
                    break;
                case GroupBox group:
                    group.ForeColor = Brass;
                    break;
                case Panel panel:
                    panel.BackColor = Ink;
                    break;
            }
            if (item.HasChildren) Decorate(item);
        }
    }

    private DialogResult ShowTavernDialog(Form dialog)
    {
        dialog.Icon = Icon ?? Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        dialog.HandleCreated += (_,_) => DarkTitle(dialog);
        if (!SystemInformation.HighContrast)
        {
            dialog.BackColor = Ink;
            dialog.ForeColor = Paper;
            Decorate(dialog);
        }
        return dialog.ShowDialog(this);
    }
}
