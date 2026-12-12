using System;
using System.Diagnostics;
using System.IO;
using System.Windows.Forms;
using Microsoft.Win32;

internal class PracticeLauncher {
    [STAThread]
    static void Main() {
        try {
            string folder = AppDomain.CurrentDomain.BaseDirectory;
            string script = Path.Combine(folder, "DuelPracticeMD", "panel.py");
            if (!File.Exists(Path.Combine(folder, "MDPro3.exe")) || !File.Exists(script)) throw new FileNotFoundException("请把完整的练习插件解压到 MDPro3.exe 所在目录。");
            string python = null;
            foreach (RegistryKey hive in new RegistryKey[]{Registry.CurrentUser, Registry.LocalMachine}) {
                using (RegistryKey versions = hive.OpenSubKey(@"Software\Python\PythonCore")) {
                    if (versions == null) continue;
                    foreach (string key in versions.GetSubKeyNames()) {
                        Version v;
                        if (!Version.TryParse(key, out v) || v < new Version(3,11)) continue;
                        using (RegistryKey install = versions.OpenSubKey(key + @"\InstallPath")) {
                            if (install == null) continue;
                            string candidate = Path.Combine(Convert.ToString(install.GetValue("")), "pythonw.exe");
                            if (File.Exists(candidate)) python = candidate;
                        }
                    }
                }
                if (python != null) break;
            }
            if (python == null) throw new FileNotFoundException("需要带 Tk 的 64 位 Python 3.11 或更新版本。");
            ProcessStartInfo info = new ProcessStartInfo(python, "-X utf8 \"" + script + "\"");
            info.WorkingDirectory = Path.GetDirectoryName(script);
            info.UseShellExecute = false;
            Process.Start(info);
        } catch (Exception ex) { MessageBox.Show(ex.Message, "MDPro3（MyCard 版）人机练习"); }
    }
}
