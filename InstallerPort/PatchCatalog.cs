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
        new PatchVariant("stock-4263658", Resource("stock-4263658.xdf.apd"), Resource("stock-4263658.xdt.apd"))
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
