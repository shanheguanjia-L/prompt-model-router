// 在 Windows 使用原生可執行檔，避免經過命令殼層重新處理引號或特殊字元。
using System;
using System.Diagnostics;
using System.IO;
using System.Text;
using System.Threading;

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

    // 無視窗的行程不一定繼承外層的管線。各方向獨立複製位元組，保留 UTF-8 與分段訊息。
    static Thread Forward(Stream source, Stream destination, bool closeInput) {
        Thread worker = new Thread(delegate() {
            try {
                byte[] buffer = new byte[16384];
                int count;
                while ((count = source.Read(buffer, 0, buffer.Length)) > 0) {
                    destination.Write(buffer, 0, count);
                    destination.Flush();
                }
            } catch (IOException) {
                // 另一端可在任一回合結束。
            } catch (ObjectDisposedException) {
                // 子行程已結束。
            } finally {
                if (closeInput) destination.Dispose();
            }
        });
        worker.IsBackground = true;
        worker.Start();
        return worker;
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
        start.RedirectStandardInput = true;
        start.RedirectStandardOutput = true;
        start.RedirectStandardError = true;
        using (Process child = Process.Start(start)) {
            Forward(Console.OpenStandardInput(), child.StandardInput.BaseStream, true);
            Thread output = Forward(child.StandardOutput.BaseStream, Console.OpenStandardOutput(), false);
            Thread error = Forward(child.StandardError.BaseStream, Console.OpenStandardError(), false);
            child.WaitForExit();
            output.Join();
            error.Join();
            return child.ExitCode;
        }
    }
}
