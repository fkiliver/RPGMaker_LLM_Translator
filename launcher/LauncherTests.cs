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
    public static void Main()
    {
        string root = Path.Combine(Path.GetTempPath(), "游戏库 " + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(root);
        string rpg = Path.Combine(root, @"RPG\星 桥");
        string unity = Path.Combine(root, @"Unity\星 桥");
        string rpgData = Path.Combine(rpg, @"www\data");
        string unityData = Path.Combine(unity, "旅店_Data");
        string json = Path.Combine(rpgData, "System.json");
        string game = Path.Combine(unity, "旅店.exe");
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
            window.Display(root, data);
            var list = (ListBox)window.Ui.FindName("Games");
            var query = (TextBox)window.Ui.FindName("Query");
            Check(list.Items.Count == 2);
            query.Text = "unity";
            Check(list.Items.Count == 1 && ((Entry)list.Items[0]).IsUnity);
            query.Text = "mv";
            Check(list.Items.Count == 1 && !((Entry)list.Items[0]).IsUnity);
            query.Text = "missing";
            Check(list.Items.Count == 0);
            window.Ui.Close();
            Console.WriteLine("Passed mixed, direct, path, file identity, UI and filter tests.");
        } finally {
            File.Delete(game);
            File.Delete(json);
            foreach (var path in new[] { unityData, unity, Path.GetDirectoryName(unity), rpgData,
                Path.GetDirectoryName(rpgData), rpg, Path.GetDirectoryName(rpg), root })
                if (Directory.Exists(path)) Directory.Delete(path);
        }
    }
}
