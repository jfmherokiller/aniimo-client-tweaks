using System.Text.Json;

namespace InstallerPort;

internal static class Program
{
    static int Main(string[] args)
    {
        bool json = args.Contains("--json");
        try
        {
            string? action = args.FirstOrDefault(x => x is "check" or "install" or "uninstall");
            int pathIndex = Array.IndexOf(args, "--game-dir");
            string? game = pathIndex >= 0 && pathIndex + 1 < args.Length ? args[pathIndex + 1] : Discover();
            int variantIndex = Array.IndexOf(args, "--variant");
            string? variantArg = variantIndex >= 0 && variantIndex + 1 < args.Length ? args[variantIndex + 1] : null;
            if (game is null && !json)
            {
                Console.Write("Aniimo game folder (containing Aniimo.exe): ");
                game = Console.ReadLine()?.Trim(' ', '"');
            }
            if (string.IsNullOrWhiteSpace(game)) throw new InvalidDataException("Aniimo game folder not found. Provide --game-dir PATH.");
            var installer = new InstallerService(game, PatchCatalog.Load());
            if (action is null && !json)
            {
                var current = installer.Check();
                Console.WriteLine($"Aniimo Client Tweaks 0.7.0: {current.State} ({current.Variant ?? "unknown"})");
                Console.WriteLine("Game folder: " + game);
                Console.Write("[1] Install  [2] Uninstall  [3] Check  [Enter] Quit: ");
                action = Console.ReadLine() switch { "1" => "install", "2" => "uninstall", "3" => "check", _ => null };
                if (action is null) return 0;
                if (action == "install" && variantArg is null)
                {
                    var compatible = installer.CompatibleVariants();
                    if (compatible.Count > 1)
                    {
                        Console.WriteLine("Compatible variants: " + string.Join(", ", compatible));
                        Console.Write("Variant (Enter = " + compatible[0] + "): ");
                        string? pick = Console.ReadLine()?.Trim();
                        variantArg = string.IsNullOrEmpty(pick) ? compatible[0] : pick;
                    }
                }
            }
            if (action is null) throw new ArgumentException("Specify check, install, or uninstall.");
            var result = action switch
            {
                "check" => installer.Check(),
                "install" => installer.Install(variantArg),
                "uninstall" => installer.Uninstall(),
                _ => throw new ArgumentException("Unknown action.")
            };
            if (json)
                Console.WriteLine(JsonSerializer.Serialize(new { state = result.State, variant = result.Variant, files = result.Files }));
            else
                Console.WriteLine($"{result.State}: {result.Files} resources, variant {result.Variant ?? "unknown"}");
            return 0;
        }
        catch (Exception ex)
        {
            if (json) Console.WriteLine(JsonSerializer.Serialize(new { state = "error", message = ex.Message }));
            else Console.Error.WriteLine("ERROR: " + ex.Message);
            if (!json && args.Length == 0) { Console.WriteLine("Press Enter to close."); Console.ReadLine(); }
            return 1;
        }
    }
    static string? Discover()
    {
        foreach (string location in new[] { Environment.ProcessPath, Environment.CurrentDirectory }.OfType<string>())
        {
            var dir = File.Exists(location) ? Path.GetDirectoryName(location) : location;
            for (int i = 0; i < 10 && dir is not null; i++, dir = Path.GetDirectoryName(dir))
                if (File.Exists(Path.Combine(dir, "Aniimo.exe"))) return dir;
        }
        return OperatingSystem.IsLinux() ? DiscoverSteamLinux() : null;
    }
    static string? DiscoverSteamLinux()
    {
        string home = Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
        var vdfs = new[] { ".steam/steam", ".local/share/Steam", ".var/app/com.valvesoftware.Steam/.local/share/Steam" }
            .Select(s => Path.Combine(home, s, "steamapps/libraryfolders.vdf")).Where(File.Exists);
        var libraries = new List<string>();
        foreach (string vdf in vdfs)
            foreach (System.Text.RegularExpressions.Match m in System.Text.RegularExpressions.Regex.Matches(
                         File.ReadAllText(vdf), "\"path\"\\s+\"([^\"]+)\""))
                libraries.Add(m.Groups[1].Value.Replace("\\\\", "\\"));
        var found = libraries.Select(l => Path.Combine(l, "steamapps/common/Aniimo"))
            .Where(d => File.Exists(Path.Combine(d, "Aniimo.exe")))
            .Select(d => Path.GetFullPath(d)).Distinct().ToList();
        return found.Count == 1 ? found[0] : null;  // ambiguous: ask instead of guessing
    }
}
