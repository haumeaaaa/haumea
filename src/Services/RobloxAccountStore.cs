using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.Json;

namespace Haumea.Services;

// One saved Roblox session. The cookie only exists in plain text in memory;
// on disk it is wrapped with Windows DPAPI for the current user.
public sealed class RobloxAccount
{
    public string Id { get; set; } = Guid.NewGuid().ToString();
    public long UserId { get; set; }
    public string Username { get; set; } = "";
    public string DisplayName { get; set; } = "";
    public string CookieProtected { get; set; } = "";
    public string AddedAt { get; set; } = "";
    public string LastUsedAt { get; set; } = "";
    public string LastScriptPath { get; set; } = "";

    [System.Text.Json.Serialization.JsonIgnore]
    public string Cookie { get; set; } = "";
}

public sealed class RobloxAccountStore
{
    public const int Version = 1;
    public const string AppName = "haumea";

    private static readonly byte[] Entropy = Encoding.UTF8.GetBytes("Haumea.roblox.v1");
    private const int CryptProtectUiForbidden = 0x1;

    private static readonly JsonSerializerOptions JsonOpts = new()
    {
        WriteIndented = true,
        PropertyNamingPolicy = JsonNamingPolicy.CamelCase
    };

    private readonly object _lock = new();
    private readonly string _path;

    public RobloxAccountStore(string? path = null)
    {
        _path = string.IsNullOrWhiteSpace(path) ? HaumeaPaths.RobloxAccountsFile : path!;
    }

    public string FilePath => _path;

    private sealed class StoreFile
    {
        public int Version { get; set; } = RobloxAccountStore.Version;
        public string App { get; set; } = AppName;
        public List<RobloxAccount> Accounts { get; set; } = new();
    }

    public List<RobloxAccount> LoadAll()
    {
        lock (_lock)
        {
            var result = new List<RobloxAccount>();
            try
            {
                if (!File.Exists(_path)) return result;
                var doc = JsonSerializer.Deserialize<StoreFile>(File.ReadAllText(_path, Encoding.UTF8), JsonOpts);
                if (doc?.Accounts == null) return result;
                foreach (var acc in doc.Accounts)
                {
                    if (acc == null || acc.UserId <= 0) continue;
                    if (string.IsNullOrEmpty(acc.Id)) acc.Id = Guid.NewGuid().ToString();
                    if (string.IsNullOrEmpty(acc.DisplayName)) acc.DisplayName = acc.Username;
                    acc.Cookie = "";
                    if (!string.IsNullOrEmpty(acc.CookieProtected))
                    {
                        try { acc.Cookie = Unprotect(acc.CookieProtected); }
                        catch { acc.Cookie = ""; }
                    }
                    result.Add(acc);
                }
            }
            catch
            {
                // A corrupt store yields no accounts; the file is left untouched.
            }
            return result;
        }
    }

    public bool SaveAll(IEnumerable<RobloxAccount> accounts)
    {
        lock (_lock)
        {
            try
            {
                var list = accounts.ToList();
                var toWrite = new List<RobloxAccount>(list.Count);
                foreach (var acc in list)
                {
                    string protectedValue;
                    if (!string.IsNullOrEmpty(acc.Cookie))
                    {
                        protectedValue = Protect(acc.Cookie);
                        acc.CookieProtected = protectedValue;
                    }
                    else
                    {
                        protectedValue = acc.CookieProtected ?? "";
                    }
                    toWrite.Add(new RobloxAccount
                    {
                        Id = acc.Id,
                        UserId = acc.UserId,
                        Username = acc.Username,
                        DisplayName = acc.DisplayName,
                        CookieProtected = protectedValue,
                        AddedAt = acc.AddedAt,
                        LastUsedAt = acc.LastUsedAt,
                        LastScriptPath = acc.LastScriptPath ?? ""
                    });
                }
                var doc = new StoreFile { Version = Version, App = AppName, Accounts = toWrite };
                string? dir = Path.GetDirectoryName(_path);
                if (!string.IsNullOrEmpty(dir)) Directory.CreateDirectory(dir);
                string tmp = _path + ".tmp";
                File.WriteAllText(tmp, JsonSerializer.Serialize(doc, JsonOpts), new UTF8Encoding(false));
                File.Move(tmp, _path, overwrite: true);
                return true;
            }
            catch
            {
                return false;
            }
        }
    }

    // ---------- DPAPI (crypt32) ----------

    [StructLayout(LayoutKind.Sequential)]
    private struct DATA_BLOB
    {
        public int cbData;
        public IntPtr pbData;
    }

    [DllImport("crypt32.dll", SetLastError = true, CharSet = CharSet.Unicode)]
    private static extern bool CryptProtectData(ref DATA_BLOB pDataIn, string? szDataDescr, ref DATA_BLOB pOptionalEntropy,
        IntPtr pvReserved, IntPtr pPromptStruct, int dwFlags, out DATA_BLOB pDataOut);

    [DllImport("crypt32.dll", SetLastError = true, CharSet = CharSet.Unicode)]
    private static extern bool CryptUnprotectData(ref DATA_BLOB pDataIn, IntPtr ppszDataDescr, ref DATA_BLOB pOptionalEntropy,
        IntPtr pvReserved, IntPtr pPromptStruct, int dwFlags, out DATA_BLOB pDataOut);

    [DllImport("kernel32.dll")]
    private static extern IntPtr LocalFree(IntPtr hMem);

    private static string Protect(string plain)
    {
        byte[] data = Encoding.UTF8.GetBytes(plain);
        return Convert.ToBase64String(Transform(data, protect: true));
    }

    private static string Unprotect(string protectedBase64)
    {
        byte[] data = Convert.FromBase64String(protectedBase64);
        return Encoding.UTF8.GetString(Transform(data, protect: false));
    }

    private static byte[] Transform(byte[] input, bool protect)
    {
        var inHandle = GCHandle.Alloc(input, GCHandleType.Pinned);
        var entropyHandle = GCHandle.Alloc(Entropy, GCHandleType.Pinned);
        try
        {
            var inBlob = new DATA_BLOB { cbData = input.Length, pbData = inHandle.AddrOfPinnedObject() };
            var entropyBlob = new DATA_BLOB { cbData = Entropy.Length, pbData = entropyHandle.AddrOfPinnedObject() };
            DATA_BLOB outBlob;
            bool ok = protect
                ? CryptProtectData(ref inBlob, "Haumea Roblox session", ref entropyBlob, IntPtr.Zero, IntPtr.Zero, CryptProtectUiForbidden, out outBlob)
                : CryptUnprotectData(ref inBlob, IntPtr.Zero, ref entropyBlob, IntPtr.Zero, IntPtr.Zero, CryptProtectUiForbidden, out outBlob);
            if (!ok)
                throw new InvalidOperationException("DPAPI failed with error " + Marshal.GetLastWin32Error());
            try
            {
                var output = new byte[outBlob.cbData];
                Marshal.Copy(outBlob.pbData, output, 0, outBlob.cbData);
                return output;
            }
            finally
            {
                if (outBlob.pbData != IntPtr.Zero) LocalFree(outBlob.pbData);
            }
        }
        finally
        {
            inHandle.Free();
            entropyHandle.Free();
        }
    }
}
