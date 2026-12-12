using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Threading.Tasks;
using System.Windows.Forms;

internal sealed class V6Setup : Form
{
    private static readonly Color Canvas = Color.FromArgb(23, 29, 26);
    private static readonly Color Surface = Color.FromArgb(34, 43, 38);
    private static readonly Color Line = Color.FromArgb(64, 79, 69);
    private static readonly Color Ink = Color.FromArgb(239, 247, 239);
    private static readonly Color Muted = Color.FromArgb(170, 189, 176);
    private static readonly Color Accent = Color.FromArgb(190, 224, 180);
    private readonly string root;
    private readonly Panel content;
    private readonly Button installTab, advancedTab, installModel, launch;
    private readonly RadioButton smallModel, largeModel;
    private readonly Label status;
    private readonly ProgressBar progress;
    private readonly TextBox output;
    private bool busy, advanced;

    public V6Setup(string root)
    {
        this.root = root;
        Text = "V6 Classic Setup";
        ClientSize = new Size(820, 606);
        FormBorderStyle = FormBorderStyle.FixedDialog;
        MaximizeBox = false;
        StartPosition = FormStartPosition.CenterScreen;
        BackColor = Canvas;
        ForeColor = Ink;
        Font = new Font("Segoe UI", 10);
        AutoScaleMode = AutoScaleMode.Dpi;

        var sidebar = new Panel { BackColor = Color.FromArgb(16, 22, 19), Bounds = new Rectangle(0, 0, 186, 606) };
        Controls.Add(sidebar);
        var brand = Caption("V6", 24, 27, 70, 39, 21, Accent, true);
        brand.AutoSize = true;
        sidebar.Controls.Add(brand);
        sidebar.Controls.Add(Caption("Classic", 78, 34, 96, 25, 12, Ink, true));
        installTab = Action("Install", 16, 102, 154, false);
        advancedTab = Action("Advanced", 16, 148, 154, false);
        installTab.Click += (s, e) => ShowPage(false);
        advancedTab.Click += (s, e) => ShowPage(true);
        sidebar.Controls.Add(installTab);
        sidebar.Controls.Add(advancedTab);
        sidebar.Controls.Add(Caption("Windows setup", 22, 558, 146, 24, 9, Muted, false));

        content = new Panel { Bounds = new Rectangle(186, 0, 634, 428) };
        Controls.Add(content);
        smallModel = new RadioButton { Checked = true, AutoSize = false };
        largeModel = new RadioButton { AutoSize = false };
        installModel = Action("Install selected model", 28, 361, 213, true);
        installModel.Click += async (s, e) => await Perform(async () =>
        {
            await InstallDesktop();
            await Run(V6Launcher.Python(root), "-u scripts\\setup_models.py --model " + (smallModel.Checked ? "1" : "2"),
                "Downloading and verifying model", "Model installation failed.");
        }, "Model ready. Open V6 to start a local chat.");
        launch = Action("Open V6", 252, 361, 116, false);
        launch.Click += (s, e) =>
        {
            try { Process.Start(Application.ExecutablePath); Close(); }
            catch (Exception error) { status.Text = error.Message; }
        };

        status = Caption("", 214, 430, 570, 26, 10, Ink, false);
        Controls.Add(status);
        progress = new ProgressBar { Bounds = new Rectangle(214, 463, 578, 7), Visible = false };
        Controls.Add(progress);
        output = new TextBox { Bounds = new Rectangle(214, 485, 578, 94), Multiline = true, ReadOnly = true,
            ScrollBars = ScrollBars.Vertical, ForeColor = Muted, BackColor = Surface,
            BorderStyle = BorderStyle.FixedSingle, Font = new Font("Consolas", 9) };
        output.AccessibleName = "Installation log";
        Controls.Add(output);
        output.Text = "Installation details will appear here.";
        ShowPage(false);
        RefreshStatus();
        FormClosing += (s, e) => { if (busy) e.Cancel = true; };
    }

    private void ShowPage(bool showAdvanced)
    {
        advanced = showAdvanced;
        installTab.BackColor = advanced ? Canvas : Surface;
        advancedTab.BackColor = advanced ? Surface : Canvas;
        while (content.Controls.Count != 0)
        {
            var child = content.Controls[0];
            content.Controls.RemoveAt(0);
            if (child != smallModel && child != largeModel && child != installModel && child != launch)
                child.Dispose();
        }
        if (advanced)
        {
            content.Controls.Add(Caption("Advanced setup", 26, 25, 560, 54, 26, Ink, true));
            content.Controls.Add(Caption("Install the desktop on its own or add optional runtimes.", 28, 86, 580, 28, 10, Muted, false));
            AddAdvanced("Desktop dependencies", "Installs Python packages into this copy of V6.", 130,
                async (s, e) => await Perform(InstallDesktop, "Desktop dependencies installed."));
            AddAdvanced("Python model runtime", "Optional for custom Python inference and the CLI.", 207,
                async (s, e) => await Perform(async () =>
                {
                    await EnsurePython();
                    await Pip("requirements.txt");
                }, "Python model packages installed."));
            AddAdvanced("Reusable-tool sandbox", "Installs the sandbox packages. Requires Node.js.", 284,
                async (s, e) => await Perform(() => Run("cmd.exe", "/d /c npm ci --ignore-scripts --prefix runtime/learning-sandbox",
                    "Installing reusable-tool sandbox", "Install Node.js with npm or check the log below."), "Reusable-tool sandbox installed."));
            return;
        }

        content.Controls.Add(Caption("Install V6 Classic", 26, 25, 560, 54, 26, Ink, true));
        content.Controls.Add(Caption("Choose a text model. Setup installs the desktop and CPU runtime.", 28, 85, 578, 26, 10, Muted, false));
        content.Controls.Add(Caption("Starter models", 28, 132, 578, 24, 11, Ink, true));
        AddModel(smallModel, "Qwen2.5 0.5B Instruct", "Quick first chat", "491 MB", 166);
        AddModel(largeModel, "Qwen2.5 1.5B Instruct", "Larger model for everyday prompts", "1.12 GB", 249);
        content.Controls.Add(installModel);
        content.Controls.Add(launch);
        launch.Enabled = V6Launcher.IsReady(root);
    }

    private void AddModel(RadioButton control, string title, string detail, string size, int top)
    {
        control.Text = title;
        control.AccessibleDescription = detail + ", " + size;
        control.Font = new Font("Segoe UI Semibold", 11);
        control.Bounds = new Rectangle(28, top, 578, 70);
        control.ForeColor = Ink;
        control.BackColor = Surface;
        control.Padding = new Padding(14, 0, 0, 18);
        content.Controls.Add(control);
        var hint = Caption(detail, 57, top + 43, 385, 19, 9, Muted, false);
        var amount = Caption(size, 503, top + 20, 81, 24, 10, Accent, true);
        amount.TextAlign = ContentAlignment.MiddleRight;
        hint.BackColor = amount.BackColor = Surface;
        hint.Click += (s, e) => control.Checked = true;
        amount.Click += (s, e) => control.Checked = true;
        content.Controls.Add(hint);
        content.Controls.Add(amount);
        hint.BringToFront();
        amount.BringToFront();
    }

    private void AddAdvanced(string title, string detail, int top, EventHandler handler)
    {
        content.Controls.Add(Caption(title, 28, top, 422, 26, 12, Ink, true));
        content.Controls.Add(Caption(detail, 28, top + 31, 440, 23, 9, Muted, false));
        var button = Action("Install", 496, top + 8, 110, false);
        button.AccessibleName = "Install " + title;
        button.Click += handler;
        content.Controls.Add(button);
    }

    private async Task Perform(Func<Task> operation, string completed)
    {
        busy = true;
        content.Enabled = installTab.Enabled = advancedTab.Enabled = false;
        output.Clear();
        try
        {
            await operation();
            status.Text = completed;
        }
        catch (Exception error) { status.Text = error.Message; }
        finally
        {
            busy = false;
            content.Enabled = installTab.Enabled = advancedTab.Enabled = true;
            progress.Visible = false;
            launch.Enabled = V6Launcher.IsReady(root);
        }
    }

    private async Task EnsurePython()
    {
        if (!File.Exists(V6Launcher.Python(root)))
            await Run("py.exe", "-3.12 -m venv .venv", "Preparing the Python environment",
                "Install Python 3.12 for Windows with the py launcher and try again.");
    }

    private async Task InstallDesktop()
    {
        await EnsurePython();
        if (!V6Launcher.IsReady(root)) await Pip("requirements\\beta.txt");
    }

    private Task Pip(string file)
    {
        return Run(V6Launcher.Python(root), "-u -m pip install -r " + file, "Installing Python dependencies",
            "Dependency installation failed. See the log below.");
    }

    private Task Run(string executable, string arguments, string step, string error)
    {
        status.Text = step;
        progress.Style = ProgressBarStyle.Marquee;
        progress.Visible = true;
        return Task.Run(() =>
        {
            var start = new ProcessStartInfo(executable, arguments) { WorkingDirectory = root, UseShellExecute = false,
                CreateNoWindow = true, RedirectStandardOutput = true, RedirectStandardError = true };
            start.EnvironmentVariables["PYTHONUTF8"] = "1";
            start.EnvironmentVariables["PIP_DISABLE_PIP_VERSION_CHECK"] = "1";
            start.StandardOutputEncoding = start.StandardErrorEncoding = System.Text.Encoding.UTF8;
            try
            {
                using (var task = new Process { StartInfo = start })
                {
                    task.OutputDataReceived += Report;
                    task.ErrorDataReceived += Report;
                    task.Start();
                    task.BeginOutputReadLine();
                    task.BeginErrorReadLine();
                    task.WaitForExit();
                    if (task.ExitCode != 0) throw new InvalidOperationException(error);
                }
            }
            catch (System.ComponentModel.Win32Exception exception)
            {
                BeginInvoke((Action)(() => output.AppendText(exception.Message + Environment.NewLine)));
                throw new InvalidOperationException(error, exception);
            }
        });
    }

    private void Report(object sender, DataReceivedEventArgs e)
    {
        if (e.Data == null) return;
        BeginInvoke((Action)(() =>
        {
            output.AppendText(e.Data + Environment.NewLine);
            int percent;
            var line = e.Data.Trim();
            if (line.EndsWith("%") && Int32.TryParse(line.TrimEnd('%'), out percent) && percent >= 0 && percent <= 100)
            {
                progress.Style = ProgressBarStyle.Continuous;
                progress.Value = percent;
            }
            else if (line.StartsWith("Downloading "))
            {
                status.Text = line;
                progress.Style = ProgressBarStyle.Marquee;
            }
        }));
    }

    private void RefreshStatus()
    {
        status.Text = V6Launcher.IsReady(root) ? "Desktop dependencies installed" : "Setup needs Python 3.12 and an internet connection.";
    }

    private static Label Caption(string text, int x, int y, int width, int height, int size, Color color, bool bold)
    {
        return new Label { Text = text, Bounds = new Rectangle(x, y, width, height), ForeColor = color,
            Font = new Font(bold ? "Segoe UI Semibold" : "Segoe UI", size), TextAlign = ContentAlignment.MiddleLeft };
    }

    private static Button Action(string text, int x, int y, int width, bool primary)
    {
        var button = new Button { Text = text, Bounds = new Rectangle(x, y, width, 40),
            FlatStyle = FlatStyle.Flat, BackColor = primary ? Accent : Surface,
            ForeColor = primary ? Canvas : Ink, Cursor = Cursors.Hand };
        button.FlatAppearance.BorderColor = primary ? Accent : Line;
        button.FlatAppearance.MouseOverBackColor = primary ? Color.FromArgb(212, 238, 205) : Line;
        return button;
    }
}
