using System.Runtime.InteropServices;
using System.Text;

namespace Haumea.Services;

// Reads another x64 process's command line through the PEB (process parameters).
public static class ProcessCommandLine
{
    [StructLayout(LayoutKind.Sequential)]
    private struct PROCESS_BASIC_INFORMATION
    {
        public IntPtr ExitStatus;
        public IntPtr PebBaseAddress;
        public IntPtr AffinityMask;
        public IntPtr BasePriority;
        public IntPtr UniqueProcessId;
        public IntPtr InheritedFromUniqueProcessId;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct UNICODE_STRING
    {
        public ushort Length;
        public ushort MaximumLength;
        public IntPtr Buffer;
    }

    private const uint PROCESS_QUERY_INFORMATION = 0x0400;
    private const uint PROCESS_VM_READ = 0x0010;

    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern IntPtr OpenProcess(uint access, bool inheritHandle, int pid);

    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool ReadProcessMemory(IntPtr handle, IntPtr address, byte[] buffer, int size, out IntPtr read);

    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool CloseHandle(IntPtr handle);

    [DllImport("ntdll.dll")]
    private static extern int NtQueryInformationProcess(IntPtr handle, int infoClass, ref PROCESS_BASIC_INFORMATION info, int length, out int returnLength);

    public static string TryGet(int pid)
    {
        if (!Environment.Is64BitProcess) return "";
        IntPtr handle = OpenProcess(PROCESS_QUERY_INFORMATION | PROCESS_VM_READ, false, pid);
        if (handle == IntPtr.Zero) return "";
        try
        {
            var pbi = new PROCESS_BASIC_INFORMATION();
            int status = NtQueryInformationProcess(handle, 0, ref pbi, Marshal.SizeOf<PROCESS_BASIC_INFORMATION>(), out _);
            if (status != 0 || pbi.PebBaseAddress == IntPtr.Zero) return "";

            if (!TryRead(handle, pbi.PebBaseAddress + 0x20, 8, out var ppBytes)) return "";
            IntPtr parameters = (IntPtr)BitConverter.ToUInt64(ppBytes, 0);
            if (parameters == IntPtr.Zero) return "";

            if (!TryRead(handle, parameters + 0x70, 16, out var usBytes)) return "";
            ushort length = BitConverter.ToUInt16(usBytes, 0);
            IntPtr buffer = (IntPtr)BitConverter.ToUInt64(usBytes, 8);
            if (length == 0 || buffer == IntPtr.Zero || length > 0x8000) return "";

            if (!TryRead(handle, buffer, length, out var textBytes)) return "";
            return Encoding.Unicode.GetString(textBytes);
        }
        catch
        {
            return "";
        }
        finally
        {
            CloseHandle(handle);
        }
    }

    private static bool TryRead(IntPtr handle, IntPtr address, int size, out byte[] data)
    {
        data = new byte[size];
        if (!ReadProcessMemory(handle, address, data, size, out var read) || read.ToInt64() != size)
        {
            data = Array.Empty<byte>();
            return false;
        }
        return true;
    }
}
