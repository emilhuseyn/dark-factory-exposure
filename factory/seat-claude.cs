// seat-claude-<seat>.exe : launch Claude Code for one Band seat with a clean, seat-only config
// directory and the seat's own Git identity. Band runs this exe in place of claude.exe and
// passes its own arguments, which are forwarded unchanged (raw command line tail).
// The seat name is taken from the exe file name: seat-claude-lead.exe -> "lead".
// The child is placed in a job object so it dies with this wrapper.
// If seat-cwd.txt sits next to the exe and names an existing folder, the seat starts there.
using System;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;

static class SeatClaude
{
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode)] static extern IntPtr CreateJobObject(IntPtr a, string n);
    [DllImport("kernel32.dll")] static extern bool SetInformationJobObject(IntPtr j, int c, IntPtr i, uint l);
    [DllImport("kernel32.dll")] static extern bool AssignProcessToJobObject(IntPtr j, IntPtr p);

    [StructLayout(LayoutKind.Sequential)] struct BASIC { public long a, b; public uint LimitFlags; public UIntPtr c, d; public uint e; public UIntPtr f; public uint g, h; }
    [StructLayout(LayoutKind.Sequential)] struct IOC { public ulong a, b, c, d, e, f; }
    [StructLayout(LayoutKind.Sequential)] struct EXT { public BASIC Basic; public IOC Io; public UIntPtr p, j, pp, jp; }

    static string Tail(string cmd)
    {
        int i = 0;
        if (cmd.Length > 0 && cmd[0] == '"') { i = cmd.IndexOf('"', 1); i = i < 0 ? cmd.Length : i + 1; }
        else { while (i < cmd.Length && cmd[i] != ' ' && cmd[i] != '\t') i++; }
        return cmd.Substring(i).TrimStart(' ', '\t');
    }

    static int Main()
    {
        string self = Path.GetFileNameWithoutExtension(Process.GetCurrentProcess().MainModule.FileName);
        string seat = self.StartsWith("seat-claude-") ? self.Substring("seat-claude-".Length) : "seat";
        string home = Environment.GetEnvironmentVariable("USERPROFILE") ?? "";
        string appdata = Environment.GetEnvironmentVariable("APPDATA") ?? "";
        string exe = Environment.GetEnvironmentVariable("DF_CLAUDE_EXE")
            ?? Path.Combine(appdata, @"npm\node_modules\@anthropic-ai\claude-code\bin\claude.exe");
        string config = Environment.GetEnvironmentVariable("DF_SEAT_CONFIG") ?? Path.Combine(home, ".df-seat-claude");
        string name = seat.Length > 0 ? char.ToUpper(seat[0]) + seat.Substring(1) : seat;

        var psi = new ProcessStartInfo(exe, Tail(Environment.CommandLine));
        psi.UseShellExecute = false;
        string cwdFile = Path.Combine(Path.GetDirectoryName(Process.GetCurrentProcess().MainModule.FileName), "seat-cwd.txt");
        if (File.Exists(cwdFile)) { string d = File.ReadAllText(cwdFile).Trim(); if (Directory.Exists(d)) psi.WorkingDirectory = d; }
        psi.EnvironmentVariables["CLAUDE_CONFIG_DIR"] = config;
        psi.EnvironmentVariables["GIT_AUTHOR_NAME"] = name + " (Band seat)";
        psi.EnvironmentVariables["GIT_COMMITTER_NAME"] = name + " (Band seat)";
        psi.EnvironmentVariables["GIT_AUTHOR_EMAIL"] = seat + "@seats.dark-factory.invalid";
        psi.EnvironmentVariables["GIT_COMMITTER_EMAIL"] = seat + "@seats.dark-factory.invalid";

        IntPtr job = CreateJobObject(IntPtr.Zero, null);
        var ext = new EXT(); ext.Basic.LimitFlags = 0x2000; // KILL_ON_JOB_CLOSE
        int len = Marshal.SizeOf(typeof(EXT)); IntPtr buf = Marshal.AllocHGlobal(len);
        Marshal.StructureToPtr(ext, buf, false); SetInformationJobObject(job, 9, buf, (uint)len);

        try
        {
            using (var p = Process.Start(psi))
            {
                AssignProcessToJobObject(job, p.Handle);
                p.WaitForExit();
                return p.ExitCode;
            }
        }
        catch (Exception e) { Console.Error.WriteLine("seat-claude: " + e.Message); return 127; }
    }
}
