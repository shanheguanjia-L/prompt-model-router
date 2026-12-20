// 在 Windows 使用原生可執行檔，避免經過命令殼層重新處理引號或特殊字元。
using System;
using System.Diagnostics;
using System.Text;

class Launcher {
    // Windows 的參數規則要求反斜線在雙引號或結尾前成對跳脫。
    static string Quote(string arg) {
        StringBuilder text = new StringBuilder("\"");
        int slashes = 0;
        foreach (char c in arg) {
            if (c == '\\') {
                slashes++;
                continue;
            }
            text.Append('\\', c == '"' ? 2 * slashes + 1 : slashes);
            text.Append(c);
            slashes = 0;
        }
        return text.Append('\\', 2 * slashes).Append('"').ToString();
    }

    static int Main(string[] args) {
        string[] command = { /*ARGS*/ };
        StringBuilder rest = new StringBuilder();
        for (int i = 1; i < command.Length; i++)
            rest.Append(Quote(command[i])).Append(' ');
        foreach (string arg in args)
            rest.Append(Quote(arg)).Append(' ');
        ProcessStartInfo start = new ProcessStartInfo(command[0], rest.ToString());
        start.UseShellExecute = false;
        start.CreateNoWindow = true;
        using (Process child = Process.Start(start)) {
            child.WaitForExit();
            return child.ExitCode;
        }
    }
}
