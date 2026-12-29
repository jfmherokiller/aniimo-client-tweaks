using System.Diagnostics;
using System.Security.Cryptography;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace InstallerPort;

public sealed record PatchVariant(string Name, byte[] Archive, byte[] Index);
public sealed record InstallStatus(string State, string? Variant, int Files);
public sealed record InstalledFile(string Relative, string Before, string After);
public sealed record InstallJournal(string Version, string Variant, string Status, List<InstalledFile> Files,
    string? Origin = null, string? OriginHash = null);

public sealed class InstallerService
{
    const string StateName = ".aniimo-client-tweaks-standalone";
    // Journal format stays compatible with existing 0.4.7 installations.
    const string Version = "0.4.7";
    static readonly string[] Bases = ["Aniimo_Data/StreamingAssets/cvs/res/lua", "Aniimo_Data/cvs/res/lua"];
    readonly string root;
    readonly IReadOnlyList<PatchVariant> variants;
    string StateDir => Full(StateName);
    string JournalPath => Full(StateName + "/active.json");
    public InstallerService(string gameRoot, IReadOnlyList<PatchVariant> supported)
    {
        root = Path.GetFullPath(gameRoot);
        if (!File.Exists(Path.Combine(root, "Aniimo.exe")))
            throw new InvalidDataException("Select the folder containing Aniimo.exe.");
        variants = supported;
    }
    static string Hash(byte[] bytes) => Convert.ToHexString(SHA256.HashData(bytes));
    static string HashFile(string path) => Convert.ToHexString(SHA256.HashData(File.ReadAllBytes(path)));
    static string Relative(string baseDir, string ext) => baseDir + "/LuaScripts." + ext;
    string Full(string relative)
    {
        if (relative.Split('/').Any(x => x is ".." or "." or "") || relative.Contains(':') || relative.StartsWith('/'))
            throw new InvalidDataException("Invalid resource path.");
        string path = Path.Combine(root, relative.Replace('/', Path.DirectorySeparatorChar));
        for (string? p = path; p is not null; p = Path.GetDirectoryName(p))
        {
            if (Path.Exists(p) && (File.GetAttributes(p) & FileAttributes.ReparsePoint) != 0)
                throw new InvalidDataException("Links inside the game folder are unsupported.");
            if (p == root) break;
        }
        return path;
    }
    static byte[] Patch(PatchVariant v, string ext) => ext == "xdf" ? v.Archive : v.Index;
    static void WriteAtomic(string path, byte[] bytes)
    {
        Directory.CreateDirectory(Path.GetDirectoryName(path)!);
        string temporary = path + ".act-" + Guid.NewGuid().ToString("N") + ".tmp";
        try
        {
            using (var stream = new FileStream(temporary, FileMode.CreateNew, FileAccess.Write, FileShare.None))
            {
                stream.Write(bytes);
                stream.Flush(true);
            }
            if (HashFile(temporary) != Hash(bytes)) throw new IOException("Temporary-file verification failed.");
            File.Move(temporary, path, true);
            if (HashFile(path) != Hash(bytes)) throw new IOException("Resource readback failed.");
        }
        finally { if (File.Exists(temporary)) File.Delete(temporary); }
    }
    void EnsureClosed()
    {
        if (OperatingSystem.IsLinux())
        {
            // Under Proton/Wine the game is a wine process: its module is the wine loader, so
            // match Aniimo.exe in any process command line instead. Fail closed: refuse if any
            // Aniimo.exe is running, since Windows-style paths can't be mapped back reliably.
            if (LinuxProcessesRunning("Aniimo.exe").Any())
                throw new InvalidOperationException("Close Aniimo before installing or uninstalling.");
            return;
        }
        foreach (var process in Process.GetProcessesByName("Aniimo"))
        {
            try
            {
                if (Path.GetFullPath(process.MainModule?.FileName ?? "")
                    .Equals(Path.Combine(root, "Aniimo.exe"), StringComparison.OrdinalIgnoreCase))
                    throw new InvalidOperationException("Close Aniimo before installing or uninstalling.");
            }
            catch (System.ComponentModel.Win32Exception)
            {
                throw new InvalidOperationException("Could not verify whether Aniimo is closed.");
            }
            finally { process.Dispose(); }
        }
    }
    public static IEnumerable<int> LinuxProcessesRunning(string exeName)
    {
        int self = Environment.ProcessId;
        foreach (string dir in Directory.EnumerateDirectories("/proc"))
        {
            if (!int.TryParse(Path.GetFileName(dir), out int pid) || pid == self) continue;
            string[] args;
            try { args = File.ReadAllText(Path.Combine(dir, "cmdline")).Split('\0', StringSplitOptions.RemoveEmptyEntries); }
            catch (IOException) { continue; }
            catch (UnauthorizedAccessException) { continue; }
            if (args.Any(a => a.Replace('\\', '/').Split('/').Last().Equals(exeName, StringComparison.OrdinalIgnoreCase)))
                yield return pid;
        }
    }
    InstallJournal? Journal()
    {
        if (!File.Exists(JournalPath)) return null;
        if (new FileInfo(JournalPath).Length > 1_048_576) throw new InvalidDataException("Oversized install journal.");
        var doc = JsonSerializer.Deserialize<InstallJournal>(File.ReadAllBytes(JournalPath));
        if (doc is null || doc.Version != Version || doc.Files is null || doc.Files.Count is < 2 or > 4 ||
            !new[] { "prepared", "installed", "restored" }.Contains(doc.Status) ||
            !variants.Any(v => v.Name == doc.Variant) ||
            doc.Files.Select(f => f.Relative).Distinct().Count() != doc.Files.Count ||
            (doc.Origin is not null && doc.Origin != ".aniimo-client-tweaks-cutscene-visual-persistence-probe") ||
            !doc.Files.All(f => Bases.Any(b => f.Relative == Relative(b, "xdf") || f.Relative == Relative(b, "xdt")) &&
                f.Before.Length == 64 && f.After.Length == 64 && f.Before.All(Uri.IsHexDigit) && f.After.All(Uri.IsHexDigit)))
            throw new InvalidDataException("Invalid install journal.");
        return doc;
    }
    void Save(InstallJournal doc) => WriteAtomic(JournalPath, JsonSerializer.SerializeToUtf8Bytes(doc, new JsonSerializerOptions { WriteIndented = true }));
    List<(string Relative, string Ext, byte[] Bytes)> Inputs()
    {
        var files = new List<(string, string, byte[])>();
        foreach (string b in Bases)
        {
            var a = Full(Relative(b, "xdf"));
            var i = Full(Relative(b, "xdt"));
            if (!File.Exists(a) && !File.Exists(i)) continue;
            if (!File.Exists(a) || !File.Exists(i)) throw new InvalidDataException("Incomplete archive/index pair: " + b);
            files.Add((Relative(b, "xdf"), "xdf", File.ReadAllBytes(a)));
            files.Add((Relative(b, "xdt"), "xdt", File.ReadAllBytes(i)));
        }
        if (files.Count == 0) throw new InvalidDataException("No Aniimo Lua resources were found.");
        return files;
    }
    List<PatchVariant> Compatible(List<(string Relative, string Ext, byte[] Bytes)> inputs) =>
        variants.Where(v => inputs.All(f => Hash(f.Bytes) == PatchCodec.Hashes(Patch(v, f.Ext)).Before)).ToList();
    public IReadOnlyList<string> CompatibleVariants() => Compatible(Inputs()).Select(v => v.Name).ToList();
    (PatchVariant Variant, List<(string Relative, byte[] Before, byte[] After)> Changes) Plan(string? name = null)
    {
        var inputs = Inputs();
        var compatible = Compatible(inputs);
        var v = name is null ? compatible.FirstOrDefault()
            : compatible.SingleOrDefault(x => x.Name == name)
                ?? throw new InvalidDataException("Variant '" + name + "' is not compatible with this game build or resource state. No files changed.");
        if (v is null)
            throw new InvalidDataException("Unsupported game build, mixed resource copies, or another mod has changed the Lua archives. No files changed.");
        var changes = inputs.Select(f => (f.Relative, Before: f.Bytes, After: PatchCodec.Apply(f.Bytes, Patch(v, f.Ext)))).ToList();
        return (v, changes);
    }
    PatchVariant? CleanVariant(List<(string Relative, string Ext, byte[] Bytes)> inputs) =>
        variants.FirstOrDefault(v => inputs.All(f => Hash(f.Bytes) == PatchCodec.Hashes(Patch(v, f.Ext)).Before));
    void ArchiveSuperseded()
    {
        // Keep, never delete: move the stale journal and its old-build backups aside.
        string stamp = DateTime.UtcNow.ToString("yyyyMMdd'T'HHmmss'Z'");
        string archive = Full(StateName + "/superseded/" + stamp);
        Directory.CreateDirectory(archive);
        string backups = Full(StateName + "/backups");
        if (Directory.Exists(backups)) Directory.Move(backups, Path.Combine(archive, "backups"));
        File.Move(JournalPath, Path.Combine(archive, "active.json"));
    }
    public InstallStatus Check()
    {
        var doc = Journal();
        var inputs = Inputs();
        if (doc is not null && doc.Status is "prepared" or "installed")
        {
            if (doc.Files.Count != inputs.Count || doc.Files.Any(f => !inputs.Any(x => x.Relative == f.Relative)))
                return new("unsupported", doc.Variant, inputs.Count);
            if (doc.Files.All(f => inputs.Any(x => x.Relative == f.Relative && Hash(x.Bytes) == f.After)))
                return new("installed", doc.Variant, inputs.Count);
            // A game update replaced every installed file with a clean, supported build: the
            // journal no longer describes the game, and its backups belong to the old build.
            if (doc.Status == "installed" &&
                doc.Files.All(f => inputs.Any(x => x.Relative == f.Relative && Hash(x.Bytes) != f.Before && Hash(x.Bytes) != f.After)) &&
                CleanVariant(inputs) is { } clean)
                return new("superseded", clean.Name, inputs.Count);
            return new("recovery_required", doc.Variant, inputs.Count);
        }
        foreach (var v in variants)
        {
            if (inputs.All(f => Hash(f.Bytes) == PatchCodec.Hashes(Patch(v, f.Ext)).Before))
                return new("compatible", v.Name, inputs.Count);
            if (inputs.All(f => Hash(f.Bytes) == PatchCodec.Hashes(Patch(v, f.Ext)).After))
                return new("external_install", v.Name, inputs.Count);
        }
        return new("unsupported", null, inputs.Count);
    }
    FileStream MutationLock()
    {
        Directory.CreateDirectory(StateDir);
        return new FileStream(Full(StateName + "/operation.lock"), FileMode.OpenOrCreate,
            FileAccess.ReadWrite, FileShare.None);
    }
    InstallStatus AdoptLegacy(InstallStatus state)
    {
        const string legacy = ".aniimo-client-tweaks-cutscene-visual-persistence-probe";
        string manifest = Full(legacy + "/active.json");
        if (!File.Exists(manifest) || new FileInfo(manifest).Length > 1_048_576)
            throw new InvalidDataException("This patch was installed elsewhere without a verified legacy backup. Refusing to adopt it.");
        byte[] manifestBytes = File.ReadAllBytes(manifest);
        using var old = JsonDocument.Parse(manifestBytes);
        var doc = old.RootElement;
        if (doc.GetProperty("schema").GetInt32() != 1 ||
            doc.GetProperty("status").GetString() != "installed" ||
            doc.GetProperty("tool_version").GetString() != "0.4.7-cutscene-photo-persistence-probe")
            throw new InvalidDataException("Legacy manifest does not describe the supported 0.4.7 installation.");
        string generation = doc.GetProperty("generation").GetString() ?? "";
        if (generation.Length != 32 || !generation.All(Uri.IsHexDigit))
            throw new InvalidDataException("Invalid legacy backup generation.");
        var v = variants.Single(x => x.Name == state.Variant);
        var inputs = Inputs();
        var records = doc.GetProperty("files").EnumerateArray().Select(r =>
            new InstalledFile(r.GetProperty("relative").GetString() ?? "",
                r.GetProperty("before").GetString()?.ToUpperInvariant() ?? "",
                r.GetProperty("after").GetString()?.ToUpperInvariant() ?? "")).ToList();
        if (records.Count != inputs.Count || records.Select(r => r.Relative).Distinct().Count() != inputs.Count ||
            records.Any(r => !inputs.Any(f => f.Relative == r.Relative && Hash(f.Bytes) == r.After &&
                 PatchCodec.Hashes(Patch(v, f.Ext)).Before == r.Before &&
                 PatchCodec.Hashes(Patch(v, f.Ext)).After == r.After)))
            throw new InvalidDataException("Legacy backup does not match every installed resource.");
        foreach (var r in records)
        {
            string source = Full(legacy + "/backups/" + generation + "/" + r.Relative);
            if (!File.Exists(source) || HashFile(source) != r.Before)
                throw new InvalidDataException("A required legacy backup is missing or damaged: " + r.Relative);
        }
        foreach (var r in records)
        {
            string source = Full(legacy + "/backups/" + generation + "/" + r.Relative);
            string target = Full(StateName + "/backups/" + r.Relative);
            if (File.Exists(target) && HashFile(target) != r.Before)
                throw new InvalidDataException("Existing standalone backup conflicts with legacy installation.");
            WriteAtomic(target, File.ReadAllBytes(source));
        }
        EnsureClosed();
        if (HashFile(manifest) != Hash(manifestBytes) || records.Any(r => HashFile(Full(r.Relative)) != r.After))
            throw new InvalidDataException("Legacy installation changed during adoption.");
        Save(new(Version, v.Name, "installed", records, legacy, Hash(manifestBytes)));
        return Check();
    }
    public InstallStatus Install(string? variantName = null)
    {
        using var gate = MutationLock();
        EnsureClosed();
        var state = Check();
        if (state.State == "installed") return state;
        if (state.State == "superseded") { ArchiveSuperseded(); state = Check(); }
        if (state.State == "external_install") return AdoptLegacy(state);
        if (state.State != "compatible") throw new InvalidDataException("Install refused: " + state.State);
        var (variant, changes) = Plan(variantName);
        long needed = checked(changes.Sum(c => (long)c.Before.Length * 2 + c.After.Length)) + 32L * 1024 * 1024;
        if (new DriveInfo(Path.GetPathRoot(root)!).AvailableFreeSpace < needed)
            throw new IOException("Not enough free space for verified backups and temporary files.");
        Directory.CreateDirectory(StateDir);
        var records = changes.Select(c => new InstalledFile(c.Relative, Hash(c.Before), Hash(c.After))).ToList();
        foreach (var c in changes)
        {
            string backup = Full(StateName + "/backups/" + c.Relative);
            if (File.Exists(backup) && HashFile(backup) != Hash(c.Before)) throw new InvalidDataException("Conflicting backup: " + backup);
            WriteAtomic(backup, c.Before);
        }
        Save(new(Version, variant.Name, "prepared", records));
        foreach (var c in changes)
        {
            EnsureClosed();
            string path = Full(c.Relative);
            if (HashFile(path) != Hash(c.Before)) throw new InvalidDataException("Resource changed during installation; uninstall to recover.");
            WriteAtomic(path, c.After);
        }
        Save(new(Version, variant.Name, "installed", records));
        return Check();
    }
    public InstallStatus Uninstall()
    {
        using var gate = MutationLock();
        EnsureClosed();
        var doc = Journal() ?? throw new InvalidDataException("No standalone-install backup exists. Refusing to uninstall an unknown installation.");
        if (doc.Status == "restored") return Check();
        if (Check().State == "superseded") { ArchiveSuperseded(); return Check(); }
        var inputs = Inputs();
        if (doc.Files.Count != inputs.Count || doc.Files.Any(f => !inputs.Any(x => x.Relative == f.Relative)))
            throw new InvalidDataException("Resource layout changed. No files restored.");
        var sources = doc.Files.Select(f => (Record: f, Path: Full(StateName + "/backups/" + f.Relative))).ToList();
        foreach (var (f, backup) in sources)
        {
            if (!File.Exists(backup) || HashFile(backup) != f.Before)
                throw new InvalidDataException("Backup is missing or damaged: " + f.Relative);
            if (!inputs.Any(x => x.Relative == f.Relative && (Hash(x.Bytes) == f.Before || Hash(x.Bytes) == f.After)))
                throw new InvalidDataException("A game file changed outside the installer: " + f.Relative);
        }
        string? legacyManifest = doc.Origin is null ? null : Full(doc.Origin + "/active.json");
        if (legacyManifest is not null && (doc.OriginHash is null || !File.Exists(legacyManifest) ||
            HashFile(legacyManifest) != doc.OriginHash))
            throw new InvalidDataException("Legacy manifest changed. Refusing to modify the game.");
        foreach (var (f, backup) in sources)
        {
            EnsureClosed();
            var path = Full(f.Relative);
            if (HashFile(path) == f.Before) continue;
            if (HashFile(path) != f.After) throw new InvalidDataException("Resource changed during restore: " + f.Relative);
            WriteAtomic(path, File.ReadAllBytes(backup));
        }
        if (legacyManifest is not null)
        {
            if (HashFile(legacyManifest) != doc.OriginHash)
                throw new InvalidDataException("Legacy manifest changed during restoration.");
            var legacy = JsonNode.Parse(File.ReadAllBytes(legacyManifest))?.AsObject() ??
                throw new InvalidDataException("Legacy manifest is malformed.");
            legacy["status"] = "restored";
            WriteAtomic(legacyManifest, JsonSerializer.SerializeToUtf8Bytes(legacy, new JsonSerializerOptions { WriteIndented = true }));
        }
        Save(doc with { Status = "restored" });
        return Check();
    }
}
