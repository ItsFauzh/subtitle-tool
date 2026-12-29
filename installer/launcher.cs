// 字幕產生器.exe：找到程式自己的 Python，用它開啟 app.py（不會跳出黑色視窗）。
// 編譯：build.ps1 會用 Windows 內建的 C# 編譯器（csc.exe）把它編成 exe，並放上圖示。
using System;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Windows.Forms;

[assembly: System.Reflection.AssemblyTitle("字幕產生器")]
[assembly: System.Reflection.AssemblyProduct("字幕產生器")]

static class Launcher
{
    [STAThread]
    static int Main(string[] args)
    {
        string dir = AppDomain.CurrentDomain.BaseDirectory;
        string[] candidates = {
            Path.Combine(dir, "runtime", "Scripts", "pythonw.exe"),  // 安裝版
            Path.Combine(dir, ".venv", "Scripts", "pythonw.exe"),    // 從原始碼資料夾執行
        };
        string py = candidates.FirstOrDefault(File.Exists);
        string app = Path.Combine(dir, "app.py");
        if (py == null || !File.Exists(app))
        {
            MessageBox.Show("字幕產生器的元件還沒安裝完成。\n請重新執行安裝程式。", "字幕產生器",
                MessageBoxButtons.OK, MessageBoxIcon.Warning);
            return 1;
        }
        string argLine = "\"" + app + "\"" + string.Concat(args.Select(a => " \"" + a.Replace("\"", "\\\"") + "\""));
        var psi = new ProcessStartInfo(py, argLine) { WorkingDirectory = dir, UseShellExecute = false };
        Process.Start(psi);
        return 0;
    }
}
