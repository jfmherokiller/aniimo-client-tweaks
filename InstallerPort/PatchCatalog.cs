namespace InstallerPort;

public static class PatchCatalog
{
    public static IReadOnlyList<PatchVariant> Load() => new[]
    {
        new PatchVariant("camera", Resource("camera.xdf.apd"), Resource("camera.xdt.apd")),
        new PatchVariant("stock", Resource("stock.xdf.apd"), Resource("stock.xdt.apd")),
        new PatchVariant("camera-3746914", Resource("camera-3746914.xdf.apd"), Resource("camera-3746914.xdt.apd")),
        new PatchVariant("stock-3746914", Resource("stock-3746914.xdf.apd"), Resource("stock-3746914.xdt.apd")),
        new PatchVariant("camera-3880756", Resource("camera-3880756.xdf.apd"), Resource("camera-3880756.xdt.apd")),
        new PatchVariant("stock-3880756", Resource("stock-3880756.xdf.apd"), Resource("stock-3880756.xdt.apd")),
        new PatchVariant("camera-4263658", Resource("camera-4263658.xdf.apd"), Resource("camera-4263658.xdt.apd")),
        new PatchVariant("stock-4263658", Resource("stock-4263658.xdf.apd"), Resource("stock-4263658.xdt.apd")),
        // 0.7.0 optional feature combinations for the current build. Base variants
        // come first so unattended selection stays on the minimal patch.
        new PatchVariant("camera-4263658-speedstam", Resource("camera-4263658-speedstam.xdf.apd"), Resource("camera-4263658-speedstam.xdt.apd")),
        new PatchVariant("camera-4263658-skillspam", Resource("camera-4263658-skillspam.xdf.apd"), Resource("camera-4263658-skillspam.xdt.apd")),
        new PatchVariant("camera-4263658-full", Resource("camera-4263658-full.xdf.apd"), Resource("camera-4263658-full.xdt.apd")),
        new PatchVariant("stock-4263658-speedstam", Resource("stock-4263658-speedstam.xdf.apd"), Resource("stock-4263658-speedstam.xdt.apd")),
        new PatchVariant("stock-4263658-skillspam", Resource("stock-4263658-skillspam.xdf.apd"), Resource("stock-4263658-skillspam.xdt.apd")),
        new PatchVariant("stock-4263658-full", Resource("stock-4263658-full.xdf.apd"), Resource("stock-4263658-full.xdt.apd"))
    };
    static byte[] Resource(string name)
    {
        var assembly = typeof(PatchCatalog).Assembly;
        var fullName = assembly.GetManifestResourceNames().Single(x => x.EndsWith("." + name, StringComparison.Ordinal));
        using var stream = assembly.GetManifestResourceStream(fullName) ?? throw new InvalidDataException("Missing patch: " + name);
        using var bytes = new MemoryStream();
        stream.CopyTo(bytes);
        return bytes.ToArray();
    }
}
