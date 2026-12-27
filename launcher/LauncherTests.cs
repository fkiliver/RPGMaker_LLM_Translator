using System;
using System.IO;
using System.Linq;
using System.Windows;
using System.Windows.Controls;
using GameTranslation;

public static class LauncherTests
{
    static void Check(bool condition)
    {
        if (!condition) throw new Exception("Launcher verification failed");
    }

    static void Reject(Action action)
    {
        try { action(); }
        catch (IOException) { return; }
        catch (InvalidDataException) { return; }
        throw new Exception("Invalid input was accepted");
    }

    [STAThread]
    public static int Main()
    {
        try { Verify(); return 0; }
        catch (Exception ex) {
            Console.WriteLine(ex.GetType().Name + ": " + ex.Message);
            Console.WriteLine(ex.StackTrace);
            return 1;
        }
    }

    static void Verify()
    {
        string root = Path.Combine(Path.GetTempPath(), "游戏库 " + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(root);
        string rpg = Path.Combine(root, @"RPG\星 桥");
        string unity = Path.Combine(root, @"Unity\星 桥");
        string rpgData = Path.Combine(rpg, @"www\data");
        string unityData = Path.Combine(unity, "旅店_Data");
        string json = Path.Combine(rpgData, "System.json");
        string game = Path.Combine(unity, "旅店.exe");
        string local = Path.Combine(root, "local");
        string state = Path.Combine(local, "SakuraRPGTools");
        string db = Path.Combine(state, "projects.sqlite3");
        string backup = Path.Combine(root, "工程备份.sqlite3");
        Environment.SetEnvironmentVariable("LOCALAPPDATA", local);
        try {
            Directory.CreateDirectory(rpgData);
            Directory.CreateDirectory(unityData);
            File.WriteAllText(json, "{}");
            File.WriteAllText(game, "not a program");

            var tools = Suite.Load();
            var data = tools.Scan(root);
            Check(data.games.Length == 2);
            Check(data.games.Single(x => x.IsUnity).Resolve(root) == unity);
            Check(data.games.Single(x => !x.IsUnity).Resolve(root) == rpg);
            Check(tools.Scan(unity).games.Single().path == ".");
            Check(tools.Scan(rpg).games.Single().engine == "MV");
            Check(Suite.Quote(root + "\\") == "\"" + root + "\"");
            Reject(() => new Entry { path = "../skip" }.Resolve(root));
            Reject(() => new Entry { path = @"C:\skip" }.Resolve(root));
            Reject(() => Suite.Quote(root + "\""));
            var stale = new Tool { file = tools.rpg.file, hash = new string('0', 64) };
            Reject(() => stale.Start("--help", true));

            var window = new Launcher(tools);
            using (var service = new ProjectHost(tools.rpg)) {
                var scanned = service.Call(new { action = "scan", root = root });
                Check(scanned.games.Length == 2 && !scanned.single && File.Exists(db));
                var original = scanned.games.Single(p => p.IsUnity);
                Check(service.Call(new { action = "scan", root = rpg }).single);
                var edit = new { id = original.id, meta = 0, pinned = true, note = "第一章", stage = "paused" };
                var saved = service.Call(new { action = "edit", edit = edit }).project;
                Check(saved.note == "第一章" && saved.meta == 1 && saved.pinned && saved.status == "已暂停");
                Reject(() => service.Call(new { action = "edit", edit = edit }));
                var target = service.Call(new { action = "open", id = original.id, family = "unity" });
                Check(target.root == unity);
                Reject(() => service.Call(new { action = "open", id = original.id, family = "rpg" }));
                var result = service.Call(new { action = "list" });
                Check(service.Call(new { action = "backup", file = backup }).saved && new FileInfo(backup).Length > 0);
                Reject(() => service.Call(new { action = "backup", file = backup }));
                window.Display(result.games);
                Check(result.games.Length == 2);
            }
            var list = (ListBox)window.Ui.FindName("Games");
            var query = (TextBox)window.Ui.FindName("Query");
            Check(list.Items.Count == 2);
            Check(((Project)list.Items[0]).pinned);
            query.Text = "第一章";
            Check(list.Items.Count == 1 && ((Project)list.Items[0]).IsUnity);
            query.Text = "unity";
            Check(list.Items.Count == 1 && ((Project)list.Items[0]).IsUnity);
            query.Text = "mv";
            Check(list.Items.Count == 1 && !((Project)list.Items[0]).IsUnity);
            query.Text = "missing";
            Check(list.Items.Count == 0);
            window.Ui.Close();
            Console.WriteLine("Passed mixed, direct, path, file identity, SQLite, metadata, pipe, UI and filter tests.");
        } finally {

            File.Delete(backup);
            File.Delete(db);
            if (Directory.Exists(state)) Directory.Delete(state);
            if (Directory.Exists(local)) Directory.Delete(local);
            File.Delete(game);
            File.Delete(json);
            foreach (var path in new[] { unityData, unity, Path.GetDirectoryName(unity), rpgData,
                Path.GetDirectoryName(rpgData), rpg, Path.GetDirectoryName(rpg), root })
                if (Directory.Exists(path)) Directory.Delete(path);
        }
    }
}
