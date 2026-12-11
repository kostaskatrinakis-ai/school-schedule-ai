using System.Security.Cryptography;
using System.Text;

namespace SchoolScheduleAI.Services;

public sealed class SecureStorage
{
    private static readonly byte[] Entropy = Encoding.UTF8.GetBytes("SchoolScheduleAI.Windows.v1");
    private static string Location(string key) => Path.Combine(AppPaths.DataRoot, "secrets", Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(key))) + ".bin");
    public string? Get(string key)
    {
        var path = Location(key);
        if (!File.Exists(path)) return null;
        try { return Encoding.UTF8.GetString(ProtectedData.Unprotect(File.ReadAllBytes(path), Entropy, DataProtectionScope.CurrentUser)); }
        catch(Exception ex) when(ex is CryptographicException or IOException)
        {
            Diagnostics.Write("Protected settings", "A saved credential could not be opened by this Windows user. Enter it again in Settings.");
            return null;
        }
    }
    public void Set(string key, string value)
    {
        var path = Location(key);
        Directory.CreateDirectory(Path.GetDirectoryName(path)!);
        var bytes = ProtectedData.Protect(Encoding.UTF8.GetBytes(value), Entropy, DataProtectionScope.CurrentUser);
        File.WriteAllBytes(path + ".tmp", bytes);
        File.Move(path + ".tmp", path, true);
    }
    public void Delete(string key) => File.Delete(Location(key));
}
