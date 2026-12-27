// Optional Windows launcher. Only the two build-time pinned applications may be started.
// Game paths are data, never commands. All game writes still require the Unity assistant's approval.
using System;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Security.Cryptography;
using System.Text;
using System.Threading.Tasks;
using System.Windows.Threading;
using System.Windows.Input;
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
                    CreateNoWindow = scan, RedirectStandardOutput = scan,
                    RedirectStandardInput = scan && arguments == "--project-host"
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

    public sealed class Project
    {
        public string id { get; set; }
        public string name { get; set; }
        public string folder { get; set; }
        public string engine { get; set; }
        public string family { get; set; }
        public string stage { get; set; }
        public string status { get; set; }
        public string description { get; set; }
        public string note { get; set; }
        public string slot { get; set; }
        public bool pinned { get; set; }
        public bool archived { get; set; }
        public bool draft { get; set; }
        public bool? installed { get; set; }
        public int meta { get; set; }
        public int policy { get; set; }
        public long opened { get; set; }
        public long updated { get; set; }
        public long exported { get; set; }
        public int done { get; set; }
        public int total { get; set; }
        public int alerts { get; set; }
        public int failures { get; set; }

        public bool IsUnity { get { return family == "unity"; } }
        public bool Active { get { return stage == "auto" && (draft || policy > 0 || installed == true); } }
        public string Pin { get { return pinned ? "★ " : ""; } }
        public string Location { get { return String.IsNullOrWhiteSpace(folder) ? name : folder + " / " + name; } }
        public string Subtitle { get { return EngineLabel + (String.IsNullOrWhiteSpace(folder) ? "" : " · " + folder); } }
        public string EngineLabel { get { return (IsUnity ? "Unity" : "RPG Maker") + (engine == "Unity" ? "" : " · " + engine); } }
        public string Label { get { return archived ? "已归档" : status; } }
        public string Action { get { return archived ? "恢复" : draft ? "继续" : "打开"; } }
        public bool NeedsReview { get { return alerts > 0 || failures > 0; } }
        public string Issues { get { return "待处理 " + (alerts + failures); } }
        public Visibility IssuesVisible { get { return NeedsReview ? Visibility.Visible : Visibility.Collapsed; } }
        public Visibility MemoVisible { get { return String.IsNullOrEmpty(note) ? Visibility.Collapsed : Visibility.Visible; } }
        public Visibility MeterVisible { get { return total > 0 ? Visibility.Visible : Visibility.Collapsed; } }
        public double Percent { get { return total == 0 ? 0 : 100.0 * done / total; } }
        public string Counter { get { return total > 0 ? (IsUnity ? "校对 " : "翻译 ") + done.ToString("N0") + " / " + total.ToString("N0")
            : IsUnity ? "未读取缓存" : "等待提取"; } }
        int Tone { get { return archived || stage == "paused" ? 0 : stage == "done" ? 3 : NeedsReview ? 2 :
            total > 0 && done == total ? 3 : done > 0 || policy > 0 || installed == true ? 1 : 0; } }
        static readonly string[] Colors = { "#536679", "#205BA7", "#945D0C", "#056158" };
        static readonly string[] Surfaces = { "#EDF1F6", "#E6EFFE", "#FFF1DB", "#DFF4EC" };
        public string Ink { get { return Colors[Tone]; } }
        public string Badge { get { return Surfaces[Tone]; } }
        static string When(long time)
        {
            if (time <= 0) return "尚未打开";
            try { return DateTimeOffset.FromUnixTimeMilliseconds(time).LocalDateTime.ToString("MM/dd HH:mm"); }
            catch (ArgumentOutOfRangeException) { return "—"; }
        }
        public string UpdatedText { get { return When(updated); } }
        public string History { get { return (opened == 0 ? "尚未打开" : "最近打开  " + When(opened)) +
            (exported == 0 ? "" : "\n上次导出  " + When(exported)); } }
        public bool Matches(string term)
        {
            return (Location + " " + EngineLabel + " " + note + " " + status).IndexOf(term, StringComparison.OrdinalIgnoreCase) >= 0;
        }
    }

    public sealed class ProjectResult
    {
        public Project[] games { get; set; }
        public Project project { get; set; }
        public string root { get; set; }
        public string error { get; set; }
        public bool single { get; set; }
        public bool saved { get; set; }
        public bool limited { get; set; }
        public int skipped { get; set; }
        public string Snapshot { get; set; }
    }

    // One pinned, private child per launcher. Its lifetime is bounded by the input pipe.
    // Pipe traffic is ASCII even on Windows installations with a non-UTF-8 code page.
    public sealed class ProjectHost : IDisposable
    {
        readonly Tool tool;
        readonly object gate = new object();
        readonly JavaScriptSerializer json = new JavaScriptSerializer { MaxJsonLength = 64 * 1024 * 1024 };
        Process child;
        bool disposed;

        public ProjectHost(Tool rpg) { tool = rpg; }
        public ProjectResult Call(object request)
        {
            lock (gate) {
                if (disposed) throw new ObjectDisposedException("ProjectHost");
                if (child == null || child.HasExited) {
                    Close();
                    child = tool.Start("--project-host", true);
                }
                string line;
                try {
                    child.StandardInput.WriteLine(Convert.ToBase64String(Encoding.UTF8.GetBytes(json.Serialize(request))));
                    child.StandardInput.Flush();
                    line = child.StandardOutput.ReadLine();
                    if (line == null) throw new IOException("工程服务已退出。请刷新工程库后重试。");
                } catch { Close(); throw; }
                ProjectResult result = json.Deserialize<ProjectResult>(line);
                if (result == null) throw new InvalidDataException("工程库未返回数据。");
                if (!String.IsNullOrEmpty(result.error)) throw new IOException(result.error);
                result.Snapshot = line;
                return result;
            }
        }
        void Close()
        {
            if (child == null) return;
            try { child.StandardInput.Close(); }
            catch (IOException) { }
            finally { child.Dispose(); child = null; }
        }
        public void Dispose()
        {
            lock (gate) { disposed = true; Close(); }
        }
    }

    public sealed class Launcher
    {
        public readonly Window Ui;
        readonly Suite tools;
        readonly ProjectHost host;
        readonly DispatcherTimer timer = new DispatcherTimer { Interval = TimeSpan.FromSeconds(5) };
        readonly string sample = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, @"RPGMaker\docs\examples\星桥驿站");
        readonly ListBox games;
        readonly TextBox query, note;
        readonly ComboBox engine, scope, order, stage;
        readonly CheckBox pin, archived;
        readonly string[] views = { "All", "Pinned", "Review", "Archive" };
        readonly string[] stages = { "auto", "paused", "done" };
        Project[] entries = new Project[0];
        Project current;
        string view = "All", snapshot;
        bool busy, editing, muted, closed, refreshing;

        T Find<T>(string name) where T : class { return (T)Ui.FindName(name); }
        void Label(string key, string value) { Find<TextBlock>(key).Text = value; }
        void Click(string key, Action action) { Find<Button>(key).Click += (s,e) => action(); }

        public Launcher(Suite suite)
        {
            tools = suite;
            host = new ProjectHost(suite.rpg);
            using (var markup = Suite.Resource("Main.xaml")) Ui = (Window)XamlReader.Load(markup);
            var work = SystemParameters.WorkArea;
            Ui.Width = Math.Max(Ui.MinWidth, Math.Min(Ui.Width, work.Width - 20));
            Ui.Height = Math.Max(Ui.MinHeight, Math.Min(Ui.Height, work.Height - 12));
            using (var stream = Suite.Resource("art.png"))
            {
                var image = new BitmapImage();
                image.BeginInit();
                image.CacheOption = BitmapCacheOption.OnLoad;
                image.DecodePixelWidth = 510;
                image.StreamSource = stream;
                image.EndInit();
                image.Freeze();
                Find<Image>("Artwork").Source = image;
            }
            games = Find<ListBox>("Games");
            query = Find<TextBox>("Query");
            note = Find<TextBox>("Note");
            scope = Find<ComboBox>("Scope");
            engine = Find<ComboBox>("Engine");
            order = Find<ComboBox>("Order");
            stage = Find<ComboBox>("Stage");
            pin = Find<CheckBox>("Pin");
            archived = Find<CheckBox>("Archived");

            foreach (var key in views) Click(key, () => Navigate(key));
            Click("Browse", () => Browse(false));
            Click("Single", () => Browse(true));
            Click("Refresh", () => Refresh(true));
            Click("Backup", Backup);
            Click("Reset", () => Navigate("All"));
            Click("Rpg", () => Launch(tools.rpg, ""));
            Click("Unity", () => Launch(tools.unity, ""));
            Click("Model", () => Launch(tools.rpg, "--model-settings"));
            Click("Save", () => Save(current, false));
            Click("Restore", () => Inspect(current));
            Click("Continue", () => Proceed(current));
            Find<Button>("Sample").Visibility = Directory.Exists(sample) ? Visibility.Visible : Visibility.Collapsed;
            Click("Sample", () => Identify(sample, false, true));
            query.TextChanged += (s,e) => Filter();
            foreach (var control in new[] { scope, engine, order }) control.SelectionChanged += (s,e) => Filter();
            note.TextChanged += (s,e) => Changed();
            stage.SelectionChanged += (s,e) => Changed();
            pin.Click += (s,e) => Changed();
            archived.Click += (s,e) => Changed();
            games.SelectionChanged += (s,e) => {
                if (muted) return;
                if (MayDiscard()) Inspect((Project)games.SelectedItem);
                else {
                    muted = true;
                    games.SelectedItem = current;
                    muted = false;
                }
            };
            games.AddHandler(Button.ClickEvent, new RoutedEventHandler((s,e) => {
                var button = e.OriginalSource as Button;
                if (button != null && button.Tag is Project) Proceed((Project)button.Tag);
            }));
            games.MouseDoubleClick += (s,e) => {
                var row = ItemsControl.ContainerFromElement(games, e.OriginalSource as DependencyObject) as ListBoxItem;
                if (row != null && row.IsSelected) Proceed((Project)row.DataContext);
            };
            Ui.PreviewKeyDown += (s,e) => {
                if (e.Key == Key.F5) { Refresh(true); e.Handled = true; }
                if (e.Key == Key.Enter && games.IsKeyboardFocusWithin && !(Keyboard.FocusedElement is Button)) {
                    Proceed(current); e.Handled = true;
                }
                if (Keyboard.Modifiers != ModifierKeys.Control) return;
                if (e.Key == Key.F) { query.Focus(); query.SelectAll(); e.Handled = true; }
                if (e.Key == Key.S && editing) { Save(current, false); e.Handled = true; }
            };
            Ui.PreviewDragOver += (s,e) => {
                e.Effects = !busy && e.Data.GetDataPresent(DataFormats.FileDrop) ? DragDropEffects.Copy : DragDropEffects.None;
                e.Handled = true;
            };
            Ui.PreviewDrop += (s,e) => {
                e.Handled = true;
                var paths = e.Data.GetData(DataFormats.FileDrop) as string[];
                if (paths != null && paths.Length == 1) Identify(paths[0], false, true);
                else Status("请一次拖入一款游戏，或拖入包含多款游戏的文件夹。", true);
            };
            Ui.Closing += (s,e) => { if (!MayDiscard()) e.Cancel = true; };
            Ui.Closed += (s,e) => { closed = true; timer.Stop(); host.Dispose(); };
            timer.Tick += (s,e) => { if (Ui.IsActive) Refresh(false); };
            Ui.Activated += (s,e) => { if (timer.IsEnabled) Refresh(false); };
            games.Tag = "wide";
            Find<Grid>("Workspace").SizeChanged += (s,e) => {
                bool compact = e.NewSize.Width < 1110;
                var width = new GridLength(compact ? 0 : 90);
                games.Tag = compact ? "compact" : "wide";
                Find<ColumnDefinition>("DateColumn").Width = width;
                Find<TextBlock>("Hint").Text = compact ? "搜索工程" : "搜索名称、目录或备注";
                Find<ColumnDefinition>("Rail").Width = new GridLength(compact ? 155 : 177);
                Find<ColumnDefinition>("InspectorColumn").Width = new GridLength(current == null ? 0 : compact ? 242 : 266);
            };
            Inspect(null);
        }

        void Status(string text, bool warning = false)
        {
            var status = Find<TextBlock>("Status");
            status.Foreground = warning ? Brushes.Firebrick : (Brush)Ui.FindResource("Sub");
            status.Text = text;
        }

        async void Backup()
        {
            if (busy) return;
            if (editing) { Status("请先保存工程信息，再备份工程库。", true); return; }
            var dialog = new Microsoft.Win32.SaveFileDialog {
                Title = "备份已保存的进度，包含游戏路径与译文，请妥善保管",
                Filter = "工程数据库 (*.sqlite3)|*.sqlite3",
                DefaultExt = ".sqlite3",
                FileName = "翻译工程-" + DateTime.Now.ToString("yyyyMMdd-HHmmss") + ".sqlite3",
                OverwritePrompt = false
            };
            if (dialog.ShowDialog(Ui) != true) return;
            var file = dialog.FileName;
            if (File.Exists(file)) { Status("不会替换已有文件，请另选备份文件名。", true); return; }
            SetBusy(true);
            Status("正在备份工程数据库…");
            try {
                var result = await Task.Run(() => host.Call(new { action = "backup", file = file }));
                if (!result.saved) throw new IOException("无法确认备份结果，请检查目标文件。");
                Status("工程库已备份并校验。文件包含游戏路径、工程备注和已保存的译文，请妥善保管。");
            } catch (Exception ex) { Fail(ex); }
            finally { SetBusy(false); }
        }

        void Browse(bool openSingle)
        {
            if (busy) return;
            using (var dlg = new Forms.FolderBrowserDialog()) {
                dlg.ShowNewFolderButton = false;
                dlg.Description = openSingle ? "选择游戏 EXE 所在目录，自动打开匹配的翻译工具" :
                    "选择包含多款游戏的文件夹。扫描不会启动游戏或写入游戏目录。";
                if (dlg.ShowDialog(new Owner(Ui)) == Forms.DialogResult.OK) Identify(dlg.SelectedPath, false, openSingle);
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
            Find<Grid>("Workspace").IsEnabled = !state;
        }

        bool MayDiscard()
        {
            return !editing || MessageBox.Show(Ui, "尚未保存工程状态或备注。要放弃这些更改吗？", "工程信息",
                MessageBoxButton.YesNo, MessageBoxImage.Question, MessageBoxResult.No) == MessageBoxResult.Yes;
        }

        void Changed()
        {
            if (muted || current == null) return;
            editing = note.Text != current.note || pin.IsChecked != current.pinned ||
                archived.IsChecked != current.archived || Stage != current.stage;
            Find<TextBlock>("NoteHint").Visibility = note.Text.Length > 0 ? Visibility.Collapsed : Visibility.Visible;
            Find<Button>("Restore").IsEnabled = Find<Button>("Save").IsEnabled = editing;
            Label("Modified", editing ? "未保存" : "");
            query.IsEnabled = scope.IsEnabled = engine.IsEnabled = order.IsEnabled = !editing;
        }
        string Stage { get { return stages[Math.Max(0, stage.SelectedIndex)]; } }
        void Inspect(Project item)
        {
            current = item;
            editing = false;
            Find<Border>("Inspector").Visibility = item == null ? Visibility.Collapsed : Visibility.Visible;
            Find<ColumnDefinition>("InspectorColumn").Width = new GridLength(item == null ? 0 : Find<Grid>("Workspace").ActualWidth < 1110 ? 242 : 266);
            query.IsEnabled = scope.IsEnabled = engine.IsEnabled = order.IsEnabled = true;
            if (item == null) return;
            muted = true;
            Label("GameTitle", item.name);
            Label("Location", item.Location);
            Label("EngineInfo", item.EngineLabel + (item.IsUnity || String.IsNullOrEmpty(item.slot) ? "" :
                " · " + (item.slot == "native" ? "游戏原始数据" : item.slot)));
            Label("Progress", item.description + (item.total > 0 ? " · " + Math.Floor(item.Percent) + "%" : ""));
            Label("LastOpen", item.History);
            note.Text = item.note ?? "";
            stage.SelectedIndex = Math.Max(0, Array.IndexOf(stages,item.stage));
            pin.IsChecked = item.pinned;
            archived.IsChecked = item.archived;
            Find<Button>("Continue").Content = item.archived ? "恢复工程" : item.draft ? "继续工作" : "打开工程";
            muted = false;
            Changed();
        }

        void Navigate(string key)
        {
            if (!MayDiscard()) return;
            muted = true;
            view = key;
            foreach (string name in views) Find<Button>(name).Tag = key == name ? "current" : "";
            Label("Title", new[] { "全部工程", "已置顶", "待复核", "已归档" }[Array.IndexOf(views, key)]);
            query.Clear();
            scope.SelectedIndex = engine.SelectedIndex = 0;
            muted = false;
            Filter();
        }

        bool Matches(Project p)
        {
            if (p.archived != (view == "Archive") || (view == "Pinned" && !p.pinned) ||
                (view == "Review" && !p.NeedsReview)) return false;
            if (engine.SelectedIndex > 0 && p.IsUnity != (engine.SelectedIndex == 2)) return false;
            switch (scope.SelectedIndex) {
                case 1: return p.stage == "auto" && !p.Active;
                case 2: return p.Active;
                case 3: return p.stage == "paused";
                case 4: return p.stage == "done";
                default: return true;
            }
        }
        void Filter(string id = null)
        {
            if (muted) return;
            if (id == null && current != null) id = current.id;
            string term = query.Text.Trim();
            Find<TextBlock>("Hint").Visibility = term.Length == 0 ? Visibility.Visible : Visibility.Collapsed;
            var result = entries.Where(p => Matches(p) && (term.Length == 0 || p.Matches(term)))
                .OrderByDescending(p => p.pinned)
                .ThenByDescending(p => order.SelectedIndex == 1 ? 0 : order.SelectedIndex == 2 ? p.alerts + p.failures : p.updated)
                .ThenBy(p => p.name, StringComparer.CurrentCultureIgnoreCase).ThenBy(p => p.folder).ToArray();
            muted = true;
            games.ItemsSource = result;
            games.SelectedItem = result.FirstOrDefault(p => p.id == id) ?? result.FirstOrDefault();
            muted = false;
            Inspect((Project)games.SelectedItem);
            if (current != null) games.ScrollIntoView(current);
            bool empty = entries.Length == 0;
            Find<StackPanel>("Blank").Visibility = result.Length == 0 ? Visibility.Visible : Visibility.Collapsed;
            Find<Button>("Reset").Visibility = empty ? Visibility.Collapsed : Visibility.Visible;
            Find<Image>("Artwork").Visibility = empty ? Visibility.Visible : Visibility.Collapsed;
            Label("Empty", empty ? "添加第一个翻译工程" : "没有匹配的工程");
            Label("EmptyHint", empty ? "扫描游戏库，或将游戏目录拖到这里。自动识别 RPG Maker 和 Unity 游戏，进度保存在本机。" :
                "试试更改关键词、引擎或工程状态。");
            Label("Count", "共 " + result.Length + " 个工程");
        }

        public void Display(Project[] items, string selected = null)
        {
            if (items == null) throw new InvalidDataException("无法读取工程列表。");
            entries = items;
            var live = entries.Where(p => !p.archived).ToArray();
            Find<Button>("Backup").IsEnabled = entries.Length > 0;
            Label("Total", live.Length.ToString("N0"));
            Label("Active", live.Count(p => p.Active).ToString("N0"));
            Label("Needs", live.Count(p => p.NeedsReview).ToString("N0"));
            Label("Done", live.Count(p => p.stage == "done").ToString("N0"));
            Filter(selected);
        }

        async void Refresh(bool manual)
        {
            if (closed || busy || refreshing || (editing && (!manual || !MayDiscard()))) return;
            if (editing) Inspect(current);
            refreshing = true;
            string previous = snapshot;
            try {
                var result = await Task.Run(() => host.Call(new { action = "list" }));
                if (busy || closed || editing || snapshot != previous) return;
                if (manual || snapshot != result.Snapshot) Display(result.games);
                snapshot = result.Snapshot;
                Label("SyncTime", "已同步  " + DateTime.Now.ToString("HH:mm:ss"));
                if (manual) Status("工程库已刷新。可以拖入游戏 EXE 或文件夹，扫描不会启动游戏。");
            } catch (Exception ex) { if (!closed) Fail(ex); }
            finally { refreshing = false; }
        }

        async void Save(Project item, bool restore)
        {
            if (busy || item == null || (editing && item != current && !MayDiscard())) return;
            object edit;
            if (restore) edit = new { id = item.id, meta = item.meta, archived = false };
            else edit = new { id = item.id, meta = item.meta, stage = Stage, note = note.Text,
                               pinned = pin.IsChecked == true, archived = archived.IsChecked == true };
            SetBusy(true);
            try {
                var reply = await Task.Run(() => host.Call(new { action = "edit", edit = edit }));
                if (closed) return;
                editing = false;
                snapshot = null;
                if (restore) Navigate("All");
                Display(entries.Select(p => p.id == item.id ? reply.project : p).ToArray(), item.id);
                Status(restore ? "已恢复工程。" : reply.project.archived ? "已归档，原有进度仍保留。可在「已归档」中恢复。" : "工程信息已保存。");
            } catch (Exception ex) { Fail(ex); }
            finally { SetBusy(false); }
        }

        void Proceed(Project item)
        {
            if (busy || item == null) return;
            if (item.archived) {
                if (editing && !MayDiscard()) return;
                Save(item, true);
            } else Launch(item.IsUnity ? tools.unity : tools.rpg, "", item);
        }

        async void Launch(Tool tool, string args, Project item = null, bool exit = false)
        {
            if (busy || closed) return;
            SetBusy(true);
            try {
                if (item != null) {
                    var reply = await Task.Run(() => host.Call(new { action = "open", id = item.id, family = item.family }));
                    if (closed) return;
                    Entry.EnsureFolder(reply.root);
                    args = "--game " + Suite.Quote(reply.root);
                }
                using (tool.Start(args, false)) { }
                Status("正在打开" + (tool == tools.unity ? " Unity 翻译工作台" : " RPG Maker 翻译工作台") +
                    "。进度会在本机同步，工作期间请保留对应的服务窗口。");
                if (exit) Ui.Close();
            } catch (Exception ex) { Fail(ex); }
            finally { SetBusy(false); }
        }

        public async void Identify(string input, bool exitAfterOpen, bool openSingle)
        {
            if (busy || !MayDiscard()) return;
            if (editing) Inspect(current);
            SetBusy(true);
            Status("正在识别目录并同步工程库…");
            Project launch = null;
            try {
                string folder = Path.GetFullPath(input);
                if (File.Exists(folder)) {
                    if (!folder.EndsWith(".exe", StringComparison.OrdinalIgnoreCase))
                        throw new IOException("请拖入游戏 EXE 或文件夹。单独的 JSON 请在 RPG Maker 工作台里打开。");
                    folder = Path.GetDirectoryName(folder);
                }
                Suite.Quote(folder);
                Entry.EnsureFolder(folder);
                var result = await Task.Run(() => host.Call(new { action = "scan", root = folder }));
                var catalog = await Task.Run(() => host.Call(new { action = "list" }));
                if (closed) return;
                int added = result.games.Select(p => p.id).Except(entries.Select(p => p.id)).Count();
                snapshot = catalog.Snapshot;
                Navigate("All");
                Display(catalog.games, result.games.Length == 0 ? null : result.games[0].id);
                Label("SyncTime", "已同步  " + DateTime.Now.ToString("HH:mm:ss"));
                if (result.games.Length == 0) {
                    Status("未识别到支持的游戏。请检查游戏是否已解压，也可单独打开工具导入 JSON 或 INI。" +
                        (result.limited ? " 已达到扫描上限。" : ""), true);
                } else {
                    Status("识别 " + result.games.Length + " 款游戏，新增 " + added + " 个工程。已有进度和备注均保留。" +
                        (result.limited ? " 已达到扫描上限，请改选较小目录。" : "") +
                        (result.skipped == 0 ? "" : " 跳过 " + result.skipped + " 个不可读目录。"));
                    if (openSingle && result.single) launch = result.games.Single();
                }
            } catch (Exception ex) { Fail(ex); }
            finally { SetBusy(false); }
            if (launch != null) Launch(launch.IsUnity ? tools.unity : tools.rpg, "", launch, exitAfterOpen);
        }

        void Fail(Exception error)
        {
            var io = error as IOException;
            Status(io == null ? "无法读取工程或启动工作台，请检查文件和访问权限。" : io.Message, true);
        }

        void Start(string[] args)
        {
            timer.Start();
            if (args.Length == 1) Identify(args[0], true, true);
            else {
                Refresh(false);
                if (args.Length > 1) Status("请一次拖入一款游戏，或拖入多个游戏所在的文件夹。", true);
            }
        }

        [STAThread]
        public static void Main(string[] args)
        {
            try {
                var app = new Application();
                var launcher = new Launcher(Suite.Load());
                launcher.Ui.ContentRendered += (s,e) => { if (!launcher.timer.IsEnabled) launcher.Start(args); };
                app.Run(launcher.Ui);
            } catch (Exception) {
                MessageBox.Show("无法初始化入口。请在解压后的目录中单独打开 RPG Maker 工作台或 Unity 助手。", "游戏翻译助手");
            }
        }
    }
}
