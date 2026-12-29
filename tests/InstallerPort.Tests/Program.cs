using InstallerPort;
using System.Buffers.Binary;
using System.Security.Cryptography;
using System.Text;

static void Equal<T>(T expected, T actual, string message) where T : notnull
{
    if (!EqualityComparer<T>.Default.Equals(expected, actual)) throw new Exception($"{message}: expected {expected}, got {actual}");
}

static byte[] Fixture(byte[] before, byte[] after)
{
    using var bytes = new MemoryStream();
    using var output = new BinaryWriter(bytes);
    output.Write(Encoding.ASCII.GetBytes("APD1"));
    output.Write((long)before.Length);
    output.Write(SHA256.HashData(before));
    output.Write(SHA256.HashData(after));
    output.Write(1);
    output.Write((long)2);
    output.Write(1);
    output.Write(before[2]);
    output.Write(after[2]);
    return bytes.ToArray();
}

var old = Encoding.ASCII.GetBytes("abcde");
var next = Encoding.ASCII.GetBytes("abXde");
var patch = Fixture(old, next);
Equal("abXde", Encoding.ASCII.GetString(PatchCodec.Apply(old, patch)), "patch bytes");
Equal("abcde", Encoding.ASCII.GetString(PatchCodec.Apply(next, patch, reverse: true)), "restore bytes");
try
{
    PatchCodec.Apply(Encoding.ASCII.GetBytes("axcde"), patch);
    throw new Exception("Unknown input was accepted");
}
catch (InvalidDataException) { }
Console.WriteLine("PatchCodec round-trip and unknown-input rejection passed");

var scratch = Path.GetTempPath();
Directory.CreateDirectory(scratch);
var root = Path.Combine(scratch, "aniimo-port-tests-" + Guid.NewGuid().ToString("N"));
try
{
    Directory.CreateDirectory(root);
    File.WriteAllBytes(Path.Combine(root, "Aniimo.exe"), Array.Empty<byte>());
    string first = "Aniimo_Data/StreamingAssets/cvs/res/lua/";
    string second = "Aniimo_Data/cvs/res/lua/";
    foreach (var dir in new[] { first, second })
    {
        Directory.CreateDirectory(Path.Combine(root, dir));
        File.WriteAllBytes(Path.Combine(root, dir, "LuaScripts.xdf"), old);
        File.WriteAllBytes(Path.Combine(root, dir, "LuaScripts.xdt"), old);
    }
    var installer = new InstallerService(root, new[] { new PatchVariant("fixture", patch, patch) });
    Equal("compatible", installer.Check().State, "initial check");
    installer.Install();
    Equal("installed", installer.Check().State, "post-install check");
    foreach (var dir in new[] { first, second })
    {
        Equal("abXde", Encoding.ASCII.GetString(File.ReadAllBytes(Path.Combine(root, dir, "LuaScripts.xdf"))), "installed archive");
        Equal("abXde", Encoding.ASCII.GetString(File.ReadAllBytes(Path.Combine(root, dir, "LuaScripts.xdt"))), "installed index");
    }
    installer.Uninstall();
    Equal("compatible", installer.Check().State, "restored check");
    foreach (var dir in new[] { first, second })
        Equal("abcde", Encoding.ASCII.GetString(File.ReadAllBytes(Path.Combine(root, dir, "LuaScripts.xdf"))), "restored archive");
    File.WriteAllBytes(Path.Combine(root, first, "LuaScripts.xdt"), Encoding.ASCII.GetBytes("axcde"));
    try { installer.Install(); throw new Exception("Partial resource set was accepted"); }
    catch (InvalidDataException) { }
    Equal("abcde", Encoding.ASCII.GetString(File.ReadAllBytes(Path.Combine(root, first, "LuaScripts.xdf"))), "preflight before writes");
    File.WriteAllBytes(Path.Combine(root, first, "LuaScripts.xdt"), old);
    foreach (var dir in new[] { first, second })
        foreach (var ext in new[] { "xdf", "xdt" })
            File.WriteAllBytes(Path.Combine(root, dir, "LuaScripts." + ext), next);
    var legacyDir = Path.Combine(root, ".aniimo-client-tweaks-cutscene-visual-persistence-probe");
    var generation = Guid.NewGuid().ToString("N");
    var legacyFiles = new List<object>();
    foreach (var dir in new[] { first, second })
        foreach (var ext in new[] { "xdf", "xdt" })
        {
            var rel = dir + "LuaScripts." + ext;
            var backup = Path.Combine(legacyDir, "backups", generation, rel);
            Directory.CreateDirectory(Path.GetDirectoryName(backup)!);
            File.WriteAllBytes(backup, old);
            legacyFiles.Add(new { relative = rel, before = Convert.ToHexString(SHA256.HashData(old)).ToLowerInvariant(), after = Convert.ToHexString(SHA256.HashData(next)).ToLowerInvariant() });
        }
    var legacyJournal = Path.Combine(legacyDir, "active.json");
    File.WriteAllText(legacyJournal, System.Text.Json.JsonSerializer.Serialize(new { schema = 1, tool_version = "0.4.7-cutscene-photo-persistence-probe", generation, status = "installed", files = legacyFiles }));
    Equal("external_install", installer.Check().State, "legacy detection");
    installer.Install();
    Equal("installed", installer.Check().State, "legacy adoption");
    installer.Uninstall();
    Equal("restored", System.Text.Json.JsonDocument.Parse(File.ReadAllBytes(legacyJournal)).RootElement.GetProperty("status").GetString()!, "legacy journal restored");
    Console.WriteLine("Installer temporary-copy install/restore, preflight, and legacy adoption passed");
}
finally { Directory.Delete(root, recursive: true); }

// The repository lives at <Aniimo>/modding/modcode/AniimoClientTweaks; ANIIMO_GAME_DIR overrides.
var game = Environment.GetEnvironmentVariable("ANIIMO_GAME_DIR")
    ?? Path.GetFullPath(Path.Combine(AppContext.BaseDirectory, "../../../../../../../../"));
if (!File.Exists(Path.Combine(game, "Aniimo.exe")))
    throw new DirectoryNotFoundException("Set ANIIMO_GAME_DIR to the Aniimo game folder.");
var variants = PatchCatalog.Load();
Equal(14, variants.Count, "embedded variants cover all supported builds and feature combinations");
foreach (var variant in variants.Where(v => v.Name is "camera" or "stock"))
{
    string stateName = variant.Name == "camera" ? ".aniimo-client-tweaks-cutscene-visual-persistence-probe" : ".aniimo-camera-axis-fix";
    var state = Path.Combine(game, stateName);
    using var active = System.Text.Json.JsonDocument.Parse(File.ReadAllBytes(Path.Combine(state, "active.json")));
    string generation = active.RootElement.GetProperty("generation").GetString()!;
    string rel = "Aniimo_Data/StreamingAssets/cvs/res/lua/";
    foreach (var (ext, bytes) in new[] { ("xdf", variant.Archive), ("xdt", variant.Index) })
    {
        byte[] baseline = File.ReadAllBytes(Path.Combine(state, "backups", generation, rel, "LuaScripts." + ext));
        byte[] patched = PatchCodec.Apply(baseline, bytes);
        Equal(Convert.ToHexString(SHA256.HashData(baseline)), Convert.ToHexString(SHA256.HashData(PatchCodec.Apply(patched, bytes, true))), "full-game patch round-trip");
        if (variant.Name == "camera")
            Equal(ext == "xdf" ? "137A492BD61DC53A0C9BD78837D3FFCC3ADF789A48C212184B360035554A3197" : "DBA4D0182245F79E2FBEAC6064D497E7961A58C1456F1FD3F147CEDFC0BB0E5E", Convert.ToHexString(SHA256.HashData(patched)), "matches pinned 0.4.7 build");
    }
}
Console.WriteLine("Both full-size game-build patch variants verified");

var fullRoot = Path.Combine(scratch, "aniimo-full-copy-" + Guid.NewGuid().ToString("N"));
try
{
    Directory.CreateDirectory(fullRoot);
    File.WriteAllBytes(Path.Combine(fullRoot, "Aniimo.exe"), []);
    var state = Path.Combine(game, ".aniimo-client-tweaks-cutscene-visual-persistence-probe");
    using var active = System.Text.Json.JsonDocument.Parse(File.ReadAllBytes(Path.Combine(state, "active.json")));
    string generation = active.RootElement.GetProperty("generation").GetString()!;
    foreach (var ext in new[] { "xdf", "xdt" })
    {
        string rel = "Aniimo_Data/StreamingAssets/cvs/res/lua/LuaScripts." + ext;
        var dest = Path.Combine(fullRoot, rel);
        Directory.CreateDirectory(Path.GetDirectoryName(dest)!);
        File.Copy(Path.Combine(state, "backups", generation, rel), dest);
    }
    var fullInstaller = new InstallerService(fullRoot, variants);
    Equal("compatible", fullInstaller.Check().State, "real baseline detected");
    Equal("installed", fullInstaller.Install().State, "full-size install");
    foreach (var ext in new[] { "xdf", "xdt" })
    {
        string rel = "Aniimo_Data/StreamingAssets/cvs/res/lua/LuaScripts." + ext;
        Equal(ext == "xdf" ? "137A492BD61DC53A0C9BD78837D3FFCC3ADF789A48C212184B360035554A3197" : "DBA4D0182245F79E2FBEAC6064D497E7961A58C1456F1FD3F147CEDFC0BB0E5E", Convert.ToHexString(SHA256.HashData(File.ReadAllBytes(Path.Combine(fullRoot, rel)))), "full-size installed readback");
    }
    Equal("compatible", fullInstaller.Uninstall().State, "full-size restore");
    foreach (var ext in new[] { "xdf", "xdt" })
    {
        string rel = "Aniimo_Data/StreamingAssets/cvs/res/lua/LuaScripts." + ext;
        Equal(Convert.ToHexString(SHA256.HashData(File.ReadAllBytes(Path.Combine(state, "backups", generation, rel)))), Convert.ToHexString(SHA256.HashData(File.ReadAllBytes(Path.Combine(fullRoot, rel)))), "full-size backup restoration");
    }
    Console.WriteLine("Full-size temporary game-copy install/restore passed");
}
finally { Directory.Delete(fullRoot, recursive: true); }

// Pinned per-build stock baselines and expected outputs: build -> (stock xdf, stock xdt,
// stock-variant xdf/xdt output, camera-variant xdf/xdt output). Baselines are located by
// hash in the live game or any mod backup, so a later game update or install does not
// invalidate the test as long as some verified copy survives.
var builds = new Dictionary<int, string[]>
{
    [3746914] = new[] { "5E3226BA019CBB8E29F2D0626A4ACD59A341D4606195648F95860C17C2C2909A", "09B6DF9258A7EB87E704D332774DFDD1581E5792936ACBFDAB993C19A4CE48FC",
        "1FE55FFAB7826EAB17430554A8D9A215DEE5D3556E0055E9F7FB6E2AA0789AF5", "664BC25E910BDF47694F8E8A7ED8AB4EFD7ABAED88C056B295B271866904891E",
        "4F65455C867FDD9BFBF27EA1C4CFC5B97AF8BDA0EE07E9A924F605695A991EF6", "9015ACA564A684909AD8B6F027DF6A92C71E634C23CF1E4AD4950C2A70287F62" },
    [3880756] = new[] { "071DCAF126A956963AF7D4947A61795C1CBE5D221236F17680964368573510C2", "AA87847743B9670F1A34350CCE77B219C6DFCDB9303C22D9E03A1D37D546E15F",
        "8E314800561CA7BDFA918B31C5B6CFD941EFF92C868B482FBB49A712F83D2892", "D574F938DD7E6FB93633EB2CDE1C41E19357E0E45256F80FE65E44B25F1C4745",
        "498FBB3A4B08D3FBB126EECEF49E781BF6C29D105D832AD598427854E1D93CF4", "5750B87DBF244781F9A5E581C4A809976FE2AB5180362F21F4A97676375002BF" },
    [4263658] = new[] { "ECB45B8CEA8E7C37ED7BA8AA32CA6BB5D65E0207511C1F4D80E214F74BA6C178", "2C2A55F52E68CFA1C5D992E9C530B7EA9C70828BC41F993EC9F3A4383CA971DD",
        "9CC6E8243AB007ECDCF630F5FBA160A5D131F65406397E0519C5985E0CE7287A", "9B9203B62EEFA2A599818E08DFC9AF7F86634B00755313DAA615E0DCF3129C01",
        "7CAF8AC51D051FED7641E107955633F77DA72D0BE8ECE24ACC109B49416DB049", "E3027DD21FEE8F701228A9A05140722A87C5CF818B428F76F9FBBBE0EFADBE6A" },
};
var hashCache = new Dictionary<string, string>();
byte[] FindBaseline(string ext, string sha)
{
    var candidates = new List<string> { Path.Combine(game, "Aniimo_Data/StreamingAssets/cvs/res/lua", "LuaScripts." + ext) };
    foreach (var dir in Directory.EnumerateDirectories(game, ".aniimo-*"))
        candidates.AddRange(Directory.EnumerateFiles(dir, "LuaScripts." + ext, SearchOption.AllDirectories));
    foreach (var file in candidates.Where(File.Exists))
    {
        if (!hashCache.TryGetValue(file, out var h))
            hashCache[file] = h = Convert.ToHexString(SHA256.HashData(File.ReadAllBytes(file)));
        if (h == sha) return File.ReadAllBytes(file);
    }
    throw new FileNotFoundException("No verified baseline copy with SHA-256 " + sha);
}

bool HasBaseline(string sha) { try { FindBaseline("xdf", sha); return true; } catch (FileNotFoundException) { return false; } }
foreach (var (build, pins) in builds)
foreach (string kind in new[] { "stock", "camera" })
{
    if (!HasBaseline(pins[0]))
    {
        // The game updated past this build and no backup of its clean files survives.
        Console.WriteLine($"{kind}-{build} SKIPPED: no verified copy of its clean baseline remains");
        continue;
    }
    string flavor = kind + "-" + build;
    var variant = variants.Single(v => v.Name == flavor);
    var candidate = Path.Combine(scratch, "aniimo-" + build + "-" + Guid.NewGuid().ToString("N"));
    try
    {
        Directory.CreateDirectory(candidate);
        File.WriteAllBytes(Path.Combine(candidate, "Aniimo.exe"), []);
        foreach (var (ext, slot) in new[] { ("xdf", 0), ("xdt", 1) })
        {
            string name = "LuaScripts." + ext;
            byte[] original = FindBaseline(ext, pins[slot]);
            byte[] baseline = original;
            if (kind == "camera")
            {
                string fixture = Path.Combine(game, "modding/modcode/AniimoClientTweaks/tests/InstallerPort.Tests/fixtures", $"camera-axis-{build}.{ext}.apd");
                baseline = PatchCodec.Apply(original, File.ReadAllBytes(fixture));
            }
            byte[] patchBytes = ext == "xdf" ? variant.Archive : variant.Index;
            byte[] result = PatchCodec.Apply(baseline, patchBytes);
            Equal(baseline.Length, result.Length, flavor + " size preserved");
            Equal(Convert.ToHexString(SHA256.HashData(baseline)), Convert.ToHexString(SHA256.HashData(PatchCodec.Apply(result, patchBytes, true))), flavor + " patch round-trip");
            Equal(pins[(kind == "stock" ? 2 : 4) + slot], Convert.ToHexString(SHA256.HashData(result)), flavor + " expected output");
            foreach (string location in new[] { "Aniimo_Data/StreamingAssets/cvs/res/lua", "Aniimo_Data/cvs/res/lua" })
            {
                string dest = Path.Combine(candidate, location, name);
                Directory.CreateDirectory(Path.GetDirectoryName(dest)!);
                File.WriteAllBytes(dest, baseline);
            }
        }
        var updated = new InstallerService(candidate, variants);
        Equal("compatible", updated.Check().State, flavor + " detected");
        Equal(flavor, updated.Install().Variant!, flavor + " installed variant");
        Equal("installed", updated.Check().State, flavor + " installed state");
        Equal("compatible", updated.Uninstall().State, flavor + " restored");
        Equal(flavor, updated.Check().Variant!, flavor + " restored variant");
        foreach (var (ext, slot) in new[] { ("xdf", 0), ("xdt", 1) })
            foreach (string location in new[] { "Aniimo_Data/StreamingAssets/cvs/res/lua", "Aniimo_Data/cvs/res/lua" })
            {
                byte[] restored = File.ReadAllBytes(Path.Combine(candidate, location, "LuaScripts." + ext));
                byte[] expectedBase = kind == "camera"
                    ? PatchCodec.Apply(FindBaseline(ext, pins[slot]), File.ReadAllBytes(Path.Combine(game, "modding/modcode/AniimoClientTweaks/tests/InstallerPort.Tests/fixtures", $"camera-axis-{build}.{ext}.apd")))
                    : FindBaseline(ext, pins[slot]);
                Equal(Convert.ToHexString(SHA256.HashData(expectedBase)), Convert.ToHexString(SHA256.HashData(restored)), flavor + " byte-exact restore " + location);
            }
        Console.WriteLine(flavor + " full-size twin-resource install/restore passed");
    }
    finally { Directory.Delete(candidate, recursive: true); }
}

// 0.7.0 feature variants: explicit selection installs the named combination on top of the
// same clean baseline; round-trip, pinned output, and byte-exact restore must hold for all.
var featureVariants = new (string Name, string[] Pins)[]
{
    ("stock-4263658-speedstam", new[] { "2EF4ECD5632F2AE6910C1F32372BE5310445146CBB1473E3C3D009CCBC9516C8", "E5D6D4AB94EF8D4A0D6441ADA245D67A879858B2AC02331533B4CAD3296464E0" }),
    ("stock-4263658-skillspam", new[] { "95E20C436526E90CBEE2FDA9FC5B9BD991094CD951D99AA0AF02FF13B797B054", "BB7B30CA770FB1AA3B1B4AEA911BC43EA737E95ACEC7B224D4EEF4CFE3444323" }),
    ("stock-4263658-full", new[] { "7EEC73ADEA532386FAB83F10010D14F632AB49219C59E04EBC2B9B7178DD0042", "CEC6A4393FCD5AF256074C54558E15CBCF653F817D884913899B870F1D35082E" }),
    ("camera-4263658-speedstam", new[] { "2F7D8009915F4E4F16C66F2BD0F66EC4C99C4167D74B077B7401EC18EFD82BCF", "7AF5A2DE41DA59807E7B890F2415F32CA8974C3788FE1EA0CE442F0F1AA74742" }),
    ("camera-4263658-skillspam", new[] { "2711B35F45491FFFD8AC6C7AF30B8A2813A71237D3A0CB484E962C99CAA54F5E", "319D44DDAC774002ED0D8B355E1372AEE3A8DABE030781D4A3D036B3FA770319" }),
    ("camera-4263658-full", new[] { "8B51876D480D0A7CDF27B44EE4C481D84C13E05FD87D521CDDCFDABD785C60BC", "447203B74B078DB3E017226C50E08865B02D1AEB08C41143240D07B28F1EA1B2" }),
};
foreach (var (name, pins) in featureVariants)
{
    bool camera = name.StartsWith("camera");
    var variant = variants.Single(v => v.Name == name);
    var candidate = Path.Combine(scratch, "aniimo-feature-" + Guid.NewGuid().ToString("N"));
    try
    {
        Directory.CreateDirectory(candidate);
        File.WriteAllBytes(Path.Combine(candidate, "Aniimo.exe"), []);
        foreach (var (ext, slot) in new[] { ("xdf", 0), ("xdt", 1) })
        {
            byte[] baseline = FindBaseline(ext, builds[4263658][slot]);
            if (camera)
                baseline = PatchCodec.Apply(baseline, File.ReadAllBytes(Path.Combine(game, "modding/modcode/AniimoClientTweaks/tests/InstallerPort.Tests/fixtures", "camera-axis-4263658." + ext + ".apd")));
            byte[] patchBytes = ext == "xdf" ? variant.Archive : variant.Index;
            byte[] result = PatchCodec.Apply(baseline, patchBytes);
            Equal(baseline.Length, result.Length, name + " size preserved");
            Equal(Convert.ToHexString(SHA256.HashData(baseline)), Convert.ToHexString(SHA256.HashData(PatchCodec.Apply(result, patchBytes, true))), name + " patch round-trip");
            Equal(pins[slot], Convert.ToHexString(SHA256.HashData(result)), name + " expected output");
            foreach (string location in new[] { "Aniimo_Data/StreamingAssets/cvs/res/lua", "Aniimo_Data/cvs/res/lua" })
            {
                string dest = Path.Combine(candidate, location, "LuaScripts." + ext);
                Directory.CreateDirectory(Path.GetDirectoryName(dest)!);
                File.WriteAllBytes(dest, baseline);
            }
        }
        var service = new InstallerService(candidate, variants);
        Equal("compatible", service.Check().State, name + " detected");
        Equal(name, service.Install(name).Variant!, name + " installed variant");
        Equal("installed", service.Check().State, name + " installed state");
        Equal("compatible", service.Uninstall().State, name + " restored");
        foreach (var (ext, slot) in new[] { ("xdf", 0), ("xdt", 1) })
        {
            byte[] restored = File.ReadAllBytes(Path.Combine(candidate, "Aniimo_Data/cvs/res/lua/LuaScripts." + ext));
            byte[] expectedBase = camera
                ? PatchCodec.Apply(FindBaseline(ext, builds[4263658][slot]), File.ReadAllBytes(Path.Combine(game, "modding/modcode/AniimoClientTweaks/tests/InstallerPort.Tests/fixtures", "camera-axis-4263658." + ext + ".apd")))
                : FindBaseline(ext, builds[4263658][slot]);
            Equal(Convert.ToHexString(SHA256.HashData(expectedBase)), Convert.ToHexString(SHA256.HashData(restored)), name + " byte-exact restore");
        }
        Console.WriteLine(name + " feature variant install/restore passed");
    }
    finally { Directory.Delete(candidate, recursive: true); }
}

// A game update that overwrote a 3746914 install with clean 3880756 files must be detected as
// superseded, archived (not deleted), and installable; nothing else may be treated that way.
foreach (string action in new[] { "install", "uninstall" })
{
    var candidate = Path.Combine(scratch, "aniimo-superseded-" + Guid.NewGuid().ToString("N"));
    try
    {
        Directory.CreateDirectory(candidate);
        File.WriteAllBytes(Path.Combine(candidate, "Aniimo.exe"), []);
        var oldPins = builds[3746914];
        var records = new List<InstalledFile>();
        foreach (var (ext, slot) in new[] { ("xdf", 0), ("xdt", 1) })
            foreach (string location in new[] { "Aniimo_Data/StreamingAssets/cvs/res/lua", "Aniimo_Data/cvs/res/lua" })
            {
                string rel = location + "/LuaScripts." + ext;
                string dest = Path.Combine(candidate, rel);
                Directory.CreateDirectory(Path.GetDirectoryName(dest)!);
                File.WriteAllBytes(dest, FindBaseline(ext, builds[4263658][slot]));
                records.Add(new InstalledFile(rel, oldPins[slot], oldPins[2 + slot]));
                string backup = Path.Combine(candidate, ".aniimo-client-tweaks-standalone/backups", rel);
                Directory.CreateDirectory(Path.GetDirectoryName(backup)!);
                File.WriteAllBytes(backup, Encoding.ASCII.GetBytes("old-build backup " + rel));
            }
        File.WriteAllBytes(Path.Combine(candidate, ".aniimo-client-tweaks-standalone/active.json"),
            System.Text.Json.JsonSerializer.SerializeToUtf8Bytes(new InstallJournal("0.4.7", "stock-3746914", "installed", records)));
        var service = new InstallerService(candidate, variants);
        Equal("superseded", service.Check().State, "stale journal over clean update detected");
        Equal("stock-4263658", service.Check().Variant!, "superseded reports the new clean variant");
        if (action == "install")
        {
            Equal("installed", service.Install().State, "install over superseded journal");
            Equal("stock-4263658", service.Check().Variant!, "superseded install variant");
            Equal("compatible", service.Uninstall().State, "uninstall after superseded install");
        }
        else Equal("compatible", service.Uninstall().State, "uninstall archives superseded journal");
        var archived = Directory.GetDirectories(Path.Combine(candidate, ".aniimo-client-tweaks-standalone/superseded"));
        Equal(1, archived.Length, "superseded journal archived once");
        Equal(true, File.Exists(Path.Combine(archived[0], "active.json")), "archived journal kept");
        Equal(4, Directory.GetFiles(Path.Combine(archived[0], "backups"), "*", SearchOption.AllDirectories).Length, "archived backups kept");
        foreach (var (ext, slot) in new[] { ("xdf", 0), ("xdt", 1) })
            Equal(builds[4263658][slot], Convert.ToHexString(SHA256.HashData(File.ReadAllBytes(Path.Combine(candidate, "Aniimo_Data/cvs/res/lua/LuaScripts." + ext)))), "clean files after " + action);
        // A file that matches nothing known must still refuse.
        File.WriteAllBytes(Path.Combine(candidate, ".aniimo-client-tweaks-standalone/active.json"),
            System.Text.Json.JsonSerializer.SerializeToUtf8Bytes(new InstallJournal("0.4.7", "stock-3746914", "installed", records)));
        File.WriteAllBytes(Path.Combine(candidate, "Aniimo_Data/cvs/res/lua/LuaScripts.xdt"), Encoding.ASCII.GetBytes("unknown"));
        Equal("recovery_required", service.Check().State, "unknown files are not superseded");
        Console.WriteLine("superseded-journal " + action + " passed");
    }
    finally { Directory.Delete(candidate, recursive: true); }
}

// Linux: a Proton/Wine game process (Windows-style Aniimo.exe argv) must block mutation.
if (OperatingSystem.IsLinux())
{
    var candidate = Path.Combine(scratch, "aniimo-proton-" + Guid.NewGuid().ToString("N"));
    using var fake = System.Diagnostics.Process.Start(new System.Diagnostics.ProcessStartInfo("bash",
        new[] { "-c", "exec -a 'Z:\\games\\Aniimo\\Aniimo.exe' sleep 60" }))!;
    try
    {
        Thread.Sleep(300);
        Equal(true, InstallerService.LinuxProcessesRunning("Aniimo.exe").Contains(fake.Id), "proton-style process detected");
        Directory.CreateDirectory(candidate);
        File.WriteAllBytes(Path.Combine(candidate, "Aniimo.exe"), []);
        foreach (var (ext, slot) in new[] { ("xdf", 0), ("xdt", 1) })
            foreach (string location in new[] { "Aniimo_Data/StreamingAssets/cvs/res/lua", "Aniimo_Data/cvs/res/lua" })
            {
                string dest = Path.Combine(candidate, location, "LuaScripts." + ext);
                Directory.CreateDirectory(Path.GetDirectoryName(dest)!);
                File.WriteAllBytes(dest, FindBaseline(ext, builds[4263658][slot]));
            }
        var service = new InstallerService(candidate, variants);
        try { service.Install(); throw new Exception("install ran while Aniimo.exe was running"); }
        catch (InvalidOperationException) { }
        Equal(builds[4263658][0], Convert.ToHexString(SHA256.HashData(File.ReadAllBytes(Path.Combine(candidate, "Aniimo_Data/cvs/res/lua/LuaScripts.xdf")))), "files untouched while running");
        fake.Kill(); fake.WaitForExit();
        Equal("installed", service.Install().State, "install after game closed");
        Equal("compatible", service.Uninstall().State, "uninstall after game closed");
        Console.WriteLine("Linux running-game guard passed");
    }
    finally { if (!fake.HasExited) fake.Kill(); if (Directory.Exists(candidate)) Directory.Delete(candidate, recursive: true); }
}
