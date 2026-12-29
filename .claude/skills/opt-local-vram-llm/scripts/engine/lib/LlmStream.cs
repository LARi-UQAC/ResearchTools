// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
// SPDX-FileContributor: Martin J.-D. Otis
// Created: 2026-12-29

// LlmStream.cs - Reads the answer of an engine line by line and stamps every line on arrival.
// Loaded by LlmTools.psm1. C# 5 only (compiler of Windows PowerShell 5.1).
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Net;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;

/// <summary>One line and its arrival time, in milliseconds since the request was sent.</summary>
public sealed class LlmLine {
  public double Ms; public string Text;
  public LlmLine(double ms, string text) { Ms = ms; Text = text; }
}

/// <summary>Complete answer: launch time on the clock of the computer, then the lines.</summary>
public sealed class LlmReply {
  public DateTime Start; public double TotalMs; public List<LlmLine> Lines = new List<LlmLine>();
}

public static class LlmRam {
  [DllImport("kernel32.dll", SetLastError = true)] static extern bool SetProcessWorkingSetSizeEx(IntPtr process, UIntPtr min, UIntPtr max, uint flags);
  const uint HardMaximum = 4;   // QUOTA_LIMITS_HARDWS_MAX_ENABLE
  /// <summary>Purpose: forbid a program to hold more than a given amount of RAM. Inputs: program started by the
  /// caller, minimum and maximum in MiB. Raises: Win32Exception when Windows refuses.</summary>
  public static void Cap(Process p, int minMiB, int maxMiB) {
    if (!SetProcessWorkingSetSizeEx(p.Handle, (UIntPtr)((ulong)minMiB << 20), (UIntPtr)((ulong)maxMiB << 20), HardMaximum)) throw new System.ComponentModel.Win32Exception();
  }
}

public static class LlmHttpStream {
  /// <summary>Purpose: send a JSON body and read the streamed answer. Inputs: address, JSON, total deadline in
  /// seconds. Output: stamped non-empty lines. Raises: TimeoutException, InvalidOperationException (HTTP error).</summary>
  public static LlmReply Post(string url, string json, int timeoutS) {
    var q = (HttpWebRequest)WebRequest.Create(url);
    q.Method = "POST"; q.ContentType = "application/json"; q.Proxy = null; q.KeepAlive = false; q.AllowAutoRedirect = false;
    q.ServicePoint.Expect100Continue = false; q.ServicePoint.UseNagleAlgorithm = false;
    q.Timeout = timeoutS * 1000; q.ReadWriteTimeout = timeoutS * 1000;
    byte[] body = new UTF8Encoding(false).GetBytes(json); q.ContentLength = body.Length;
    var r = new LlmReply(); bool expired = false;
    r.Start = DateTime.Now; var w = Stopwatch.StartNew();
    // The timeouts above apply to each read: this timer bounds the whole answer.
    using (new Timer(_ => { expired = true; q.Abort(); }, null, timeoutS * 1000, Timeout.Infinite)) {
      try {
        using (var s = q.GetRequestStream()) s.Write(body, 0, body.Length);
        using (var a = (HttpWebResponse)q.GetResponse())
        using (var t = new StreamReader(a.GetResponseStream(), new UTF8Encoding(false), false, 1024)) {
          string l; while ((l = t.ReadLine()) != null) if (l.Length > 0) r.Lines.Add(new LlmLine(w.Elapsed.TotalMilliseconds, l));
        }
      } catch (Exception e) {
        if (expired) throw new TimeoutException("No complete answer after " + timeoutS + " s.");
        var we = e as WebException; if (we == null || we.Response == null) throw;
        using (var t = new StreamReader(we.Response.GetResponseStream(), Encoding.UTF8)) {
          string m = t.ReadToEnd();
          throw new InvalidOperationException("HTTP " + (int)((HttpWebResponse)we.Response).StatusCode + ": " + m.Substring(0, Math.Min(300, m.Length)));
        }
      }
    }
    r.TotalMs = w.Elapsed.TotalMilliseconds; return r;
  }
}

/// <summary>An engine without HTTP API, driven by lines on its standard input and output.</summary>
public sealed class LlmTalk : IDisposable {
  readonly Queue<KeyValuePair<long, string>> queue = new Queue<KeyValuePair<long, string>>();
  readonly StreamWriter log; bool ended;
  public Process Process;

  /// <summary>Purpose: start the program. Inputs: program, arguments, log file for the standard error. The
  /// environment is the one of the caller.</summary>
  public LlmTalk(string exe, string arguments, string logFile) {
    log = new StreamWriter(new FileStream(logFile, FileMode.Create, FileAccess.Write, FileShare.ReadWrite), new UTF8Encoding(false)); log.AutoFlush = true;
    Process = new Process(); Process.StartInfo = new ProcessStartInfo(exe, arguments) { UseShellExecute = false, CreateNoWindow = true, WorkingDirectory = Path.GetDirectoryName(exe),
      RedirectStandardInput = true, RedirectStandardOutput = true, RedirectStandardError = true, StandardOutputEncoding = Encoding.UTF8, StandardErrorEncoding = Encoding.UTF8 };
    // With a UTF-8 console, .NET Framework sends a byte order mark to the program at start: checked here, never sent silently.
    if (Console.InputEncoding.GetPreamble().Length > 0) Console.InputEncoding = new UTF8Encoding(false);
    try { Process.Start(); } catch { log.Dispose(); throw; }
    Launch(delegate {
      string l; while ((l = Process.StandardOutput.ReadLine()) != null) { long t = Stopwatch.GetTimestamp(); lock (queue) { queue.Enqueue(new KeyValuePair<long, string>(t, l)); Monitor.PulseAll(queue); } }
      lock (queue) { ended = true; Monitor.PulseAll(queue); }
    });
    Launch(delegate { string l; while ((l = Process.StandardError.ReadLine()) != null) lock (log) { if (log.BaseStream != null) log.WriteLine(l); } });
  }
  static void Launch(ThreadStart a) { var t = new Thread(delegate() { try { a(); } catch (IOException) { } catch (ObjectDisposedException) { } }); t.IsBackground = true; t.Start(); }

  /// <summary>Purpose: send a line (empty: none) and read until a line starts with Last. Inputs: line, expected
  /// start, deadline in seconds. Output: stamped lines. Raises: InvalidOperationException (the engine answers ERR
  /// or stops), TimeoutException.</summary>
  public LlmReply Ask(string line, string last, int timeoutS) {
    var r = new LlmReply(); r.Start = DateTime.Now; long t0 = Stopwatch.GetTimestamp(); long limit = t0 + timeoutS * Stopwatch.Frequency;
    if (!string.IsNullOrEmpty(line)) {
      byte[] b = Encoding.ASCII.GetBytes(line + "\n");
      try { Process.StandardInput.BaseStream.Write(b, 0, b.Length); Process.StandardInput.BaseStream.Flush(); } catch (IOException) { throw new InvalidOperationException("The engine stopped."); }
    }
    while (true) {
      KeyValuePair<long, string> x;
      lock (queue) {
        while (queue.Count == 0) {
          if (ended) throw new InvalidOperationException("The engine stopped.");
          long left = (limit - Stopwatch.GetTimestamp()) * 1000 / Stopwatch.Frequency;
          if (left <= 0) throw new TimeoutException("No '" + last + "' line after " + timeoutS + " s.");
          Monitor.Wait(queue, (int)Math.Min(left, 1000));
        }
        x = queue.Dequeue();
      }
      if (x.Value.StartsWith("ERR", StringComparison.Ordinal)) throw new InvalidOperationException("The engine refused: " + x.Value);
      r.TotalMs = (x.Key - t0) * 1000.0 / Stopwatch.Frequency; r.Lines.Add(new LlmLine(r.TotalMs, x.Value));
      if (x.Value.StartsWith(last, StringComparison.Ordinal)) return r;
    }
  }
  public void Dispose() { lock (log) log.Dispose(); }
}
