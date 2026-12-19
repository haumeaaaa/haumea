namespace Haumea.Services.Auth;

// ECDSA P-256 public key (SubjectPublicKeyInfo DER, base64) that verifies the
// license records signed by the owner's issuer. Only this public key ships
// with the app; the signing private key never leaves the issuer machine.
public static class LicensePublicKey
{
    public const string SpkiBase64 = "MFkwEwYHKoZIzj0CAQYIKoZIzj0DAQcDQgAE3NUHe3tyWTevPIy0RGCFikYBSNRkMrFFb29Y8dV57V3Giwzbji/3Glb10NhnJWYsJGxfEdzG2qe7iaC0mdK6Tw==";
}
