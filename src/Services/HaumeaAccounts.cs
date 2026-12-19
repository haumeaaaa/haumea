using System.IO;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;

namespace Haumea.Services;

public sealed class HaumeaAccount
{
    public string Id { get; set; } = "";
    public string Name { get; set; } = "";
    public string Salt { get; set; } = "";
    public string PasswordHash { get; set; } = "";
    public int Iterations { get; set; } = HaumeaAccounts.DefaultIterations;
    public string Key { get; set; } = "";
    public string KeyId { get; set; } = "";
    public string CreatedAt { get; set; } = "";
}

public sealed class AccountsFile
{
    public int Version { get; set; } = 1;
    public string App { get; set; } = "haumea";
    public string UpdatedAt { get; set; } = "";
    public List<HaumeaAccount> Accounts { get; set; } = new();
}

// Local Haumea accounts persisted at %LOCALAPPDATA%\Haumea\accounts.json.
// Passwords are stored only as PBKDF2-HMAC-SHA256 hashes with a random salt.
// Each account is tied to one single-use license key; UpdateKey rebinds the
// account to a fresh, unused key when the previous one has expired.
public static class HaumeaAccounts
{
    public const int DefaultIterations = 120_000;
    public const int MinNameLength = 2;
    public const int MaxNameLength = 32;
    public const int MinPasswordLength = 6;
    public const int MaxPasswordLength = 128;
    public const int HashBytes = 32;
    public const int SaltBytes = 16;

    private const int MinIterations = 1_000;
    private const int MaxIterations = 2_000_000;

    private static readonly JsonSerializerOptions JsonOpts = new()
    {
        PropertyNamingPolicy = JsonNamingPolicy.CamelCase,
        PropertyNameCaseInsensitive = true,
        WriteIndented = true,
    };

    public static string StoreFile => HaumeaPaths.AccountsFile;

    public static List<HaumeaAccount> LoadAll()
    {
        try
        {
            string path = StoreFile;
            if (!File.Exists(path)) return new List<HaumeaAccount>();
            var parsed = JsonSerializer.Deserialize<AccountsFile>(File.ReadAllText(path), JsonOpts);
            if (parsed?.Accounts == null) return new List<HaumeaAccount>();
            return parsed.Accounts.Where(IsUsable).ToList();
        }
        catch
        {
            return new List<HaumeaAccount>();
        }
    }

    public static bool HasAccounts => LoadAll().Count > 0;

    public static HaumeaAccount? FindById(string? id)
    {
        string wanted = (id ?? "").Trim();
        if (wanted.Length == 0) return null;
        return LoadAll().FirstOrDefault(a => string.Equals(a.Id, wanted, StringComparison.OrdinalIgnoreCase));
    }

    public static HaumeaAccount? FindByName(string? name)
    {
        string wanted = NameKey(name);
        if (wanted.Length == 0) return null;
        return LoadAll().FirstOrDefault(a => string.Equals(NameKey(a.Name), wanted, StringComparison.Ordinal));
    }

    public static string NormalizeName(string? raw)
    {
        if (string.IsNullOrWhiteSpace(raw)) return "";
        return string.Join(" ", raw.Trim().Split((char[]?)null, StringSplitOptions.RemoveEmptyEntries));
    }

    public static string NameKey(string? name) => NormalizeName(name).ToLowerInvariant();

    public static string? ValidateName(string? raw)
    {
        string name = NormalizeName(raw);
        if (name.Length == 0) return "Enter a name.";
        if (name.Length < MinNameLength || name.Length > MaxNameLength)
            return $"Name must be {MinNameLength} to {MaxNameLength} characters.";
        foreach (char c in name)
        {
            if (char.IsLetterOrDigit(c) || c == ' ' || c == '.' || c == '_' || c == '-') continue;
            return "Name can only use letters, numbers, spaces, dots, underscores and hyphens.";
        }
        return null;
    }

    public static string? ValidatePassword(string? raw)
    {
        string password = raw ?? "";
        if (password.Length == 0) return "Enter a password.";
        if (password.Length < MinPasswordLength) return $"Password must be at least {MinPasswordLength} characters.";
        if (password.Length > MaxPasswordLength) return $"Password must be at most {MaxPasswordLength} characters.";
        return null;
    }

    public static HaumeaAccount Create(string name, string password, string key, string keyId, DateTime? nowUtc = null)
    {
        string normalized = NormalizeName(name);
        string? nameError = ValidateName(normalized);
        if (nameError != null) throw new ArgumentException(nameError, nameof(name));
        string? passwordError = ValidatePassword(password);
        if (passwordError != null) throw new ArgumentException(passwordError, nameof(password));

        byte[] salt = RandomNumberGenerator.GetBytes(SaltBytes);
        byte[] hash = Derive(password, salt, DefaultIterations, HashBytes);
        return new HaumeaAccount
        {
            Id = Guid.NewGuid().ToString().ToLowerInvariant(),
            Name = normalized,
            Salt = Convert.ToHexString(salt).ToLowerInvariant(),
            PasswordHash = Convert.ToHexString(hash).ToLowerInvariant(),
            Iterations = DefaultIterations,
            Key = key,
            KeyId = keyId,
            CreatedAt = (nowUtc ?? DateTime.UtcNow).ToUniversalTime().ToString("yyyy-MM-ddTHH:mm:ss.fffZ", System.Globalization.CultureInfo.InvariantCulture),
        };
    }

    public static bool VerifyPassword(HaumeaAccount? account, string? password)
    {
        if (account == null || password == null) return false;
        try
        {
            byte[] salt = Convert.FromHexString(account.Salt);
            byte[] expected = Convert.FromHexString(account.PasswordHash);
            if (salt.Length == 0 || expected.Length == 0) return false;
            int iterations = Math.Clamp(account.Iterations, MinIterations, MaxIterations);
            byte[] actual = Derive(password, salt, iterations, expected.Length);
            return actual.Length == expected.Length && CryptographicOperations.FixedTimeEquals(actual, expected);
        }
        catch
        {
            return false;
        }
    }

    public static bool Add(HaumeaAccount account, out string error)
    {
        error = "";
        try
        {
            var accounts = LoadAll();
            string wanted = NameKey(account.Name);
            if (accounts.Any(a => string.Equals(NameKey(a.Name), wanted, StringComparison.Ordinal)))
            {
                error = "That name is already registered.";
                return false;
            }
            accounts.Add(account);
            return SaveAll(accounts, out error);
        }
        catch (Exception ex)
        {
            error = ex.Message;
            return false;
        }
    }

    // Rebinds an existing account to a new key (recovery after expiry). The
    // password hash, name and id stay untouched; only Key/KeyId change.
    public static bool UpdateKey(string? accountId, string key, string keyId, out string error)
    {
        error = "";
        try
        {
            string wanted = (accountId ?? "").Trim();
            var accounts = LoadAll();
            var account = accounts.FirstOrDefault(a => string.Equals(a.Id, wanted, StringComparison.OrdinalIgnoreCase));
            if (account == null)
            {
                error = "Account not found.";
                return false;
            }
            string normalizedKey = (key ?? "").Trim();
            if (normalizedKey.Length == 0)
            {
                error = "Key is required.";
                return false;
            }
            account.Key = normalizedKey;
            account.KeyId = (keyId ?? "").Trim();
            return SaveAll(accounts, out error);
        }
        catch (Exception ex)
        {
            error = ex.Message;
            return false;
        }
    }

    public static bool SaveAll(IReadOnlyList<HaumeaAccount> accounts, out string error)
    {
        error = "";
        string path = StoreFile;
        string tmp = path + "." + Environment.ProcessId + ".tmp";
        try
        {
            Directory.CreateDirectory(Path.GetDirectoryName(path)!);
            var payload = new AccountsFile
            {
                Version = 1,
                App = "haumea",
                UpdatedAt = DateTime.UtcNow.ToString("yyyy-MM-ddTHH:mm:ss.fffZ", System.Globalization.CultureInfo.InvariantCulture),
                Accounts = accounts.ToList(),
            };
            File.WriteAllText(tmp, JsonSerializer.Serialize(payload, JsonOpts), new UTF8Encoding(false));
            File.Move(tmp, path, overwrite: true);
            return true;
        }
        catch (Exception ex)
        {
            error = ex.Message;
            try
            {
                if (File.Exists(tmp)) File.Delete(tmp);
            }
            catch
            {
                // Best-effort cleanup of the temporary file.
            }
            return false;
        }
    }

    private static bool IsUsable(HaumeaAccount? account)
    {
        if (account == null) return false;
        if (string.IsNullOrWhiteSpace(account.Id) || string.IsNullOrWhiteSpace(account.Name)) return false;
        if (string.IsNullOrWhiteSpace(account.Salt) || string.IsNullOrWhiteSpace(account.PasswordHash)) return false;
        if (string.IsNullOrWhiteSpace(account.Key)) return false;
        try
        {
            return Convert.FromHexString(account.Salt).Length > 0
                && Convert.FromHexString(account.PasswordHash).Length > 0;
        }
        catch
        {
            return false;
        }
    }

    private static byte[] Derive(string password, byte[] salt, int iterations, int length) =>
        Rfc2898DeriveBytes.Pbkdf2(password, salt, iterations, HashAlgorithmName.SHA256, length);
}
