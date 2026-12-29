using System.Security.Cryptography;
using System.Text;

namespace InstallerPort;

public static class PatchCodec
{
    public static byte[] Apply(byte[] input, byte[] patch, bool reverse = false)
    {
        try
        {
            using var reader = new BinaryReader(new MemoryStream(patch, false));
            if (Encoding.ASCII.GetString(reader.ReadBytes(4)) != "APD1") throw new InvalidDataException("Invalid patch header.");
            long length = reader.ReadInt64();
            byte[] beforeHash = reader.ReadBytes(32), afterHash = reader.ReadBytes(32);
            if (length != input.LongLength || beforeHash.Length != 32 || afterHash.Length != 32 ||
                !SHA256.HashData(input).AsSpan().SequenceEqual(reverse ? afterHash : beforeHash))
                throw new InvalidDataException("Resource hash/length is not a supported baseline.");
            int count = reader.ReadInt32();
            if (count < 0 || count > 1_000_000) throw new InvalidDataException("Invalid patch span count.");
            byte[] output = (byte[])input.Clone();
            long end = 0;
            for (int i = 0; i < count; i++)
            {
                long offset = reader.ReadInt64();
                int size = reader.ReadInt32();
                if (size <= 0 || offset < end || offset > input.LongLength || size > input.LongLength - offset)
                    throw new InvalidDataException("Invalid patch span.");
                byte[] oldBytes = reader.ReadBytes(size), newBytes = reader.ReadBytes(size);
                if (oldBytes.Length != size || newBytes.Length != size)
                    throw new InvalidDataException("Truncated patch span.");
                byte[] expected = reverse ? newBytes : oldBytes;
                if (!input.AsSpan((int)offset, size).SequenceEqual(expected))
                    throw new InvalidDataException("Patch span did not match resource.");
                (reverse ? oldBytes : newBytes).CopyTo(output, (int)offset);
                end = offset + size;
            }
            if (reader.BaseStream.Position != reader.BaseStream.Length ||
                !SHA256.HashData(output).AsSpan().SequenceEqual(reverse ? beforeHash : afterHash))
                throw new InvalidDataException("Patched resource failed verification.");
            return output;
        }
        catch (EndOfStreamException e) { throw new InvalidDataException("Truncated patch.", e); }
    }

    public static (string Before, string After) Hashes(byte[] patch)
    {
        if (patch.Length < 76 || Encoding.ASCII.GetString(patch, 0, 4) != "APD1")
            throw new InvalidDataException("Invalid patch header.");
        return (Convert.ToHexString(patch.AsSpan(12, 32)), Convert.ToHexString(patch.AsSpan(44, 32)));
    }
}
