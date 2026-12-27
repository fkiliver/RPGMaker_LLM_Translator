// Optional Windows launcher. Only the two build-time pinned applications may be started.
// Game paths are data, never commands. All game writes still require the Unity assistant's approval.
using System;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Security.Cryptography;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Markup;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using Forms = System.Windows.Forms;

namespace GameTranslation
{
    public sealed class Entry
    {
        public string engine { get; set; }
        public string path { get; set; }
        public bool IsUnity { get { return engine == "Unity" || engine == "IL2CPP"; } }
        public string Name { get { return Path.GetFileName(Relative); } }
        public string Relative { get { return path.Replace('/', '\\'); } }
        public string Label { get { return (IsUnity ? "Unity" : "RPG Maker") +
            (engine == "Unity" ? "" : " · " + engine) + "  →"; } }
        public string Accent { get { return IsUnity ? "#FEACC4" : "#7DE4D8"; } }

        public string Resolve(string root)
        {
            if (path == ".") return root;
            if (String.IsNullOrWhiteSpace(path) || Path.IsPathRooted(path) || path.Contains(':'))
                throw new InvalidDataException();
            string folder = root;
            foreach (string name in path.Split('/', '\\'))
            {
                if (name == "." || name == ".." || name.Length == 0 || name.EndsWith(".") || name.EndsWith(" "))
                    throw new InvalidDataException();
                folder = Path.Combine(folder, name);
                EnsureFolder(folder);
            }
            return folder;
        }

        public static void EnsureFolder(string path)
        {
            if (!Directory.Exists(path) || (File.GetAttributes(path) & FileAttributes.ReparsePoint) != 0)
                throw new IOException("游戏目录已移动或是目录链接，请重新选择。");
        }
    }

    public sealed class Index
    {
        public Entry[] games { get; set; }
        public bool limited { get; set; }
        public int skipped { get; set; }
    }

    public sealed class Tool
    {
        public string file { get; set; }
        public string hash { get; set; }

        // No shell or executable search path. Reject an incomplete or mixed-version bundle.
        public Process Start(string arguments, bool scan)
        {
            string exe = Path.GetFullPath(Path.Combine(AppDomain.CurrentDomain.BaseDirectory, file));
            Entry.EnsureFolder(Path.GetDirectoryName(exe));
            if (!File.Exists(exe) || (File.GetAttributes(exe) & FileAttributes.ReparsePoint) != 0)
                throw new IOException("工具不完整，请将整个压缩包解压到同一目录。");
            using (var stream = new FileStream(exe, FileMode.Open, FileAccess.Read, FileShare.Read))
            using (var sha = SHA256.Create())
            {
                string actual = BitConverter.ToString(sha.ComputeHash(stream)).Replace("-", "");
                if (!String.Equals(hash, actual, StringComparison.OrdinalIgnoreCase))
                    throw new IOException("工具文件与本次合包不一致，请重新解压或单独打开对应工具。");
                return Process.Start(new ProcessStartInfo(exe, arguments) {
                    WorkingDirectory = Path.GetDirectoryName(exe), UseShellExecute = false,
                    CreateNoWindow = scan, RedirectStandardOutput = scan
                });
            }
        }
    }

    public sealed class Suite
    {
        public Tool unity { get; set; }
        public Tool rpg { get; set; }
        public static Stream Resource(string name)
        {
            return Assembly.GetExecutingAssembly().GetManifestResourceStream(name);
        }
        public static Suite Load()
        {
            using (var reader = new StreamReader(Resource("tools.json")))
                return new JavaScriptSerializer().Deserialize<Suite>(reader.ReadToEnd());
        }
        public static string Quote(string folder)
        {
            if (String.IsNullOrWhiteSpace(folder) || folder.Contains('"') || !Path.IsPathRooted(folder))
                throw new InvalidDataException();
            string canonical = Path.GetFullPath(folder);
            if (canonical.Length <= Path.GetPathRoot(canonical).Length)
                throw new IOException("请选择具体游戏目录或游戏库，不能选择整个盘符。");
            return "\"" + canonical.TrimEnd('\\', '/') + "\"";
        }
        public Index Scan(string root)
        {
            Entry.EnsureFolder(root);
            using (var child = rpg.Start("--scan-library " + Quote(root), true))
            {
                string text = child.StandardOutput.ReadToEnd();
                child.WaitForExit();
                if (child.ExitCode != 0)
                    throw new IOException("无法扫描所选文件夹。请检查访问权限或改选较小的目录。");
                var result = new JavaScriptSerializer { MaxJsonLength = 16 * 1024 * 1024 }.Deserialize<Index>(text);
                if (result == null || result.games == null || result.games.Length > 2400)
                    throw new InvalidDataException();
                return result;
            }
        }
    }

    public sealed class Launcher
    {
        public readonly Window Ui;
        readonly Suite tools;
        readonly string sample = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, @"RPGMaker\docs\examples\星桥驿站");
        string root;
        Entry[] entries = new Entry[0];
        bool busy;
        T Find<T>(string name) where T : class { return (T)Ui.FindName(name); }

        public Launcher(Suite suite)
        {
            tools = suite;
            using (var markup = Suite.Resource("Main.xaml")) Ui = (Window)XamlReader.Load(markup);
            using (var stream = Suite.Resource("art.png"))
            {
                var image = new BitmapImage();
                image.BeginInit();
                image.CacheOption = BitmapCacheOption.OnLoad;
                image.DecodePixelWidth = 1350;
                image.StreamSource = stream;
                image.EndInit();
                image.Freeze();
                Find<ImageBrush>("Artwork").ImageSource = image;
            }
            Find<Button>("Browse").Click += (s, e) => Browse();
            Find<Button>("Home").Click += (s, e) => ShowIndex(false);
            Find<Button>("Recent").Click += (s, e) => {
                ShowIndex(true);
                Filter();
                Find<TextBox>("Query").Focus();
                Status("已回到上一次扫描结果。选择游戏后会重新核对目录。");
            };
            Find<Button>("Rpg").Click += (s, e) => Open(tools.rpg, "", false);
            Find<Button>("Unity").Click += (s, e) => Open(tools.unity, "", false);
            Find<Button>("Model").Click += (s, e) => Open(tools.rpg, "--model-settings", false);
            Find<Button>("Sample").Visibility = Directory.Exists(sample) ? Visibility.Visible : Visibility.Collapsed;
            Find<Button>("Sample").Click += (s, e) => Identify(sample, false);
            Find<TextBox>("Query").TextChanged += (s, e) => Filter();
            Find<ListBox>("Games").AddHandler(Button.ClickEvent, new RoutedEventHandler((s, e) => {
                var button = e.OriginalSource as Button;
                if (button != null && button.Tag is Entry) Select((Entry)button.Tag, false);
            }));
            Ui.PreviewDragOver += (s, e) => {
                e.Effects = !busy && e.Data.GetDataPresent(DataFormats.FileDrop) ? DragDropEffects.Copy : DragDropEffects.None;
                e.Handled = true;
            };
            Ui.PreviewDrop += (s, e) => {
                e.Handled = true;
                var paths = e.Data.GetData(DataFormats.FileDrop) as string[];
                if (paths != null && paths.Length == 1) Identify(paths[0], false);
                else Status("请一次拖入一款游戏，或拖入包含多款游戏的文件夹。", true);
            };
        }

        void Status(string text, bool warning = false)
        {
            var status = Find<TextBlock>("Status");
            status.Foreground = warning ? Brushes.LightSalmon : Brushes.LightSteelBlue;
            status.Text = text;
        }

        void Browse()
        {
            if (busy) return;
            using (var dlg = new Forms.FolderBrowserDialog()) {
                dlg.ShowNewFolderButton = false;
                dlg.Description = "选择一款游戏的根目录，或包含多款游戏的文件夹";
                if (dlg.ShowDialog(new Owner(Ui)) == Forms.DialogResult.OK) Identify(dlg.SelectedPath, false);
            }
        }
        sealed class Owner : Forms.IWin32Window
        {
            public IntPtr Handle { get; private set; }
            public Owner(Window w) { Handle = new System.Windows.Interop.WindowInteropHelper(w).Handle; }
        }

        void SetBusy(bool state)
        {
            busy = state;
            foreach (var name in new[] { "Browse", "Sample", "Tools", "Library", "Find", "Model" })
                Find<UIElement>(name).IsEnabled = !state;
        }

        public void ShowIndex(bool show)
        {
            Find<Grid>("Tools").Visibility = show ? Visibility.Collapsed : Visibility.Visible;
            Find<Button>("Recent").Visibility = !show && entries.Length > 0 ? Visibility.Visible : Visibility.Collapsed;
            Find<Grid>("Library").Visibility = Find<StackPanel>("Find").Visibility =
                show ? Visibility.Visible : Visibility.Collapsed;
            Find<TextBlock>("Title").Text = show ? "我的游戏库" : "直接打开工具";
            if (!show) Status("可拖入游戏、选择游戏库，也可单独打开任一工具。");
        }

        void Filter()
        {
            string term = Find<TextBox>("Query").Text.Trim();
            Find<TextBlock>("Hint").Visibility = term.Length == 0 ? Visibility.Visible : Visibility.Collapsed;
            var result = entries.Where(x => (x.path + " " + x.Label).IndexOf(term, StringComparison.OrdinalIgnoreCase) >= 0).ToArray();
            Find<ListBox>("Games").ItemsSource = result;
            Find<TextBlock>("Empty").Visibility = result.Length == 0 ? Visibility.Visible : Visibility.Collapsed;
            Find<TextBlock>("Title").Text = "我的游戏库  ·  " + result.Length + " 款";
        }

        public void Display(string directory, Index data)
        {
            root = directory;
            entries = data.games;
            ShowIndex(true);
            Find<TextBox>("Query").Clear();
            Filter();
            Status(Path.GetFileName(root) + "  ·  选择游戏后会打开相应工具。" +
                   (data.limited ? " 已到扫描上限，请改选较小的目录。" : "") +
                   (data.skipped == 0 ? "" : " 跳过 " + data.skipped + " 个不可读目录。"));
        }

        public async void Identify(string input, bool exitAfterOpen)
        {
            if (busy) return;
            SetBusy(true);
            Status("正在本机识别游戏，请稍候…");
            try {
                string folder = Path.GetFullPath(input);
                if (File.Exists(folder)) {
                    if (!folder.EndsWith(".exe", StringComparison.OrdinalIgnoreCase))
                        throw new IOException("请拖入游戏 EXE 或文件夹。单独的 JSON 请在 RPG Maker 工作台里打开。");
                    folder = Path.GetDirectoryName(folder);
                }
                folder = Path.GetFullPath(folder);
                Index result = await Task.Run(() => tools.Scan(folder));
                if (!Ui.IsVisible) return;
                if (result.games.Length == 1 && result.games[0].path == ".") {
                    SetBusy(false);
                    Open(result.games[0].IsUnity ? tools.unity : tools.rpg, "--game " + Suite.Quote(folder), exitAfterOpen);
                } else if (result.games.Length == 0) {
                    ShowIndex(false);
                    Status("未找到可识别的游戏。请选解压后的游戏目录，或单独打开工具导入 JSON / INI。", true);
                } else {
                    Display(folder, result);
                }
            } catch (Exception ex) { Fail(ex); }
            finally { SetBusy(false); }
        }

        void Select(Entry game, bool exitAfterOpen)
        {
            if (busy) return;
            try {
                Entry.EnsureFolder(root);
                string folder = game.Resolve(root);
                Open(game.IsUnity ? tools.unity : tools.rpg, "--game " + Suite.Quote(folder), exitAfterOpen);
            } catch (Exception ex) { Fail(ex); }
        }

        void Open(Tool tool, string args, bool exitAfterOpen)
        {
            if (busy) return;
            try {
                using (tool.Start(args, false)) { }
                Status("正在打开" + (tool == tools.unity ? " SakuraTranslator" : " RPG Maker 工作台") +
                    "。使用期间请保留对应的本机服务窗口。");
                if (exitAfterOpen) Ui.Close();
            } catch (Exception ex) { Fail(ex); }
        }

        void Fail(Exception error)
        {
            var io = error as IOException;
            Status(io == null ? "无法打开所选目录或工具，请检查文件和访问权限。" : io.Message, true);
        }

        [STAThread]
        public static void Main(string[] args)
        {
            try {
                var app = new Application();
                var launcher = new Launcher(Suite.Load());
                if (args.Length == 1)
                    launcher.Ui.ContentRendered += (s, e) => launcher.Identify(args[0], true);
                else if (args.Length > 1)
                    launcher.Status("请一次拖入一款游戏，或拖入多个游戏所在的文件夹。", true);
                app.Run(launcher.Ui);
            } catch (Exception) {
                MessageBox.Show("无法初始化入口。请在解压后的目录中单独打开 RPG Maker 工作台或 Unity 助手。", "游戏翻译助手");
            }
        }
    }
}
