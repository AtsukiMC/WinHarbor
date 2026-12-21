// Interactive smoke test for the .NET Framework-compatible Windows Forms runtime.
using System;
using System.IO;
using System.Text;
using System.Windows.Forms;

internal static class Managed
{
    [STAThread]
    private static int Main(string[] args)
    {
        if (args.Length != 1)
            return 2;

        using (var window = new Form())
        using (var input = new TextBox())
        using (var save = new Button())
        {
            window.Text = "WinHarbor Mono Test";
            window.StartPosition = FormStartPosition.CenterScreen;
            window.Width = 430;
            window.Height = 145;
            input.SetBounds(24, 15, 360, 28);
            input.Text = args[0];
            save.SetBounds(276, 55, 108, 32);
            save.Text = "Save";
            save.DialogResult = DialogResult.OK;
            window.Controls.Add(input);
            window.Controls.Add(save);
            window.AcceptButton = save;
            if (window.ShowDialog() != DialogResult.OK)
                return 3;
            File.WriteAllText(@"C:\managed.txt", input.Text, new UTF8Encoding(false));
        }
        return 0;
    }
}
