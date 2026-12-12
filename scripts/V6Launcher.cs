using System;
using System.Diagnostics;
using System.IO;
using System.Windows.Forms;

[assembly: System.Reflection.AssemblyTitle("V6 Classic")]
[assembly: System.Reflection.AssemblyProduct("V6 Classic")]

internal static class V6Launcher
{
    [STAThread]
    private static void Main(string[] args)
    {
        string root = AppDomain.CurrentDomain.BaseDirectory;
        string script = Path.Combine(root, "scripts", "beta_ui.py");
        try
        {
            if (!File.Exists(script))
                throw new FileNotFoundException("Extract the full archive and keep V6.exe beside Setup V6.cmd.");
            if (Array.IndexOf(args, "--setup") >= 0 || !IsReady(root))
            {
                Application.EnableVisualStyles();
                Application.SetCompatibleTextRenderingDefault(false);
                Application.Run(new V6Setup(root));
            }
            else Launch(root);
        }
        catch (Exception error)
        {
            MessageBox.Show(error.Message, "V6 Classic", MessageBoxButtons.OK, MessageBoxIcon.Error);
        }
    }

    internal static bool IsReady(string root)
    {
        string packages = Path.Combine(root, ".venv", "Lib", "site-packages");
        return File.Exists(Python(root)) && Directory.Exists(Path.Combine(packages, "fastapi")) &&
            Directory.Exists(Path.Combine(packages, "uvicorn")) &&
            Directory.Exists(Path.Combine(packages, "webview"));
    }

    internal static string Python(string root)
    {
        return Path.Combine(root, ".venv", "Scripts", "python.exe");
    }

    internal static void Launch(string root)
    {
            var script = Path.Combine(root, "scripts", "beta_ui.py");
            var start = new ProcessStartInfo(Python(root), "\"" + script + "\" --desktop");
            start.WorkingDirectory = root;
            start.UseShellExecute = false;
            start.CreateNoWindow = true;
            start.EnvironmentVariables.Remove("V6_BETA_API_URL");
            start.EnvironmentVariables.Remove("V6_API_TOKEN");
            start.EnvironmentVariables.Remove("V6_PLAYER_URL");
            start.EnvironmentVariables.Remove("V6_PLAYER_TOKEN");
            start.EnvironmentVariables["V6_AGENT_DATA_ROOT"] = Path.Combine(root, "data", "beta");

            using (var child = Process.Start(start))
            {
                child.WaitForExit();
                if (child.ExitCode != 0)
                    throw new InvalidOperationException("V6 could not start. See logs/beta/desktop-launch.log.");
            }
    }
}
