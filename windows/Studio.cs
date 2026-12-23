using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;
using System.Runtime.InteropServices;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

[assembly: System.Reflection.AssemblyProduct("映序工坊")]
[assembly: System.Reflection.AssemblyTitle("映序工坊 · Windows 创作工作台")]
[assembly: System.Reflection.AssemblyVersion("0.7.0.0")]

sealed class Studio : Form {
    [DllImport("user32.dll")] static extern bool SetProcessDpiAwarenessContext(IntPtr context);
    [DllImport("user32.dll")] static extern bool SetForegroundWindow(IntPtr hwnd);
    [DllImport("user32.dll")] static extern bool ShowWindow(IntPtr hwnd, int action);
    [DllImport("user32.dll", CharSet=CharSet.Unicode)] static extern IntPtr FindWindow(string cls, string title);
    const string Caption = "映序工坊 · 创作工作台";
    static string root = AppDomain.CurrentDomain.BaseDirectory;
    static string workspace = File.Exists(Path.Combine(root,"portable.flag"))
        ? Path.GetFullPath(Path.Combine(root,"..","Workspace")) : null;
    static string data = Environment.GetEnvironmentVariable("YINGXU_STUDIO_DATA") ??
        (workspace==null ? Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"YingXuStudio")
                         : Path.Combine(workspace,"Data"));
    readonly WebView2 view = new WebView2();
    readonly Process backend = new Process();
    readonly bool check;
    string origin, key;
    volatile bool stopping;
    bool picker;
    Task drain;
    static int code = 1;

    [STAThread] static int Main(string[] args) {
        bool test = args.Contains("--smoke-test");
        if(test && String.IsNullOrEmpty(Environment.GetEnvironmentVariable("YINGXU_STUDIO_DATA"))) return 2;
        using(var single = new Mutex(false, test ? @"Local\YingXuStudioCheck" : @"Local\YingXuStudioMain")) {
            try {
                if(!single.WaitOne(0)) {
                    IntPtr other = FindWindow(null, Caption);
                    if(other != IntPtr.Zero){ShowWindow(other,9); SetForegroundWindow(other);}
                    return 0;
                }
            } catch(AbandonedMutexException) {}
            try {
                Directory.CreateDirectory(data);
                try {SetProcessDpiAwarenessContext(new IntPtr(-4));} catch(EntryPointNotFoundException){}
                Application.EnableVisualStyles();
                Application.SetCompatibleTextRenderingDefault(false);
                Application.Run(new Studio(test));
            } catch(Exception ex) {
                Log(ex.ToString());
                if(!test) MessageBox.Show(ex.Message, Caption);
            }
            return code;
        }
    }
    static void Log(string msg) {
        try { File.AppendAllText(Path.Combine(data,"desktop.log"), DateTime.Now.ToString("s")+"  "+msg+Environment.NewLine,Encoding.UTF8); }
        catch(IOException) {}
    }
    Studio(bool test) {
        check = test;
        Text = Caption;
        Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        StartPosition = FormStartPosition.CenterScreen;
        var area = Screen.PrimaryScreen.WorkingArea;
        Size = new Size(Math.Min(area.Width,1480), Math.Min(area.Height,960));
        MinimumSize = new Size(920,620);
        BackColor = Color.FromArgb(19,23,34);
        var loading = new Label {Text="映序工坊    正在打开本地工作台…",Dock=DockStyle.Fill,TextAlign=ContentAlignment.MiddleCenter,ForeColor=Color.White,Font=new Font("Microsoft YaHei UI",14)};
        Controls.Add(loading);
        view.Dock = DockStyle.Fill;
        Controls.Add(view);
        loading.BringToFront();
        if(check) { Opacity=0; ShowInTaskbar=false; }
        Shown += async (s,e) => {
            try {
                var start = Start(loading);
                if(await Task.WhenAny(start, Task.Delay(180000)) != start) throw new TimeoutException("本地服务启动超时");
                await start;
                loading.Dispose();
                if(check) await Verify();
                code=0;
                if(check) Close();
            } catch(Exception ex) { Fail(ex); }
        };
    }
    void Fail(Exception ex) {
        if(stopping) return;
        code=1;
        Log(ex.ToString());
        if(!check) MessageBox.Show(this,"工作台无法正常运行。请确认文件已完整解压，系统已安装 Microsoft Edge WebView2 运行时。\n\n"+ex.Message+"\n\n日志位于 "+Path.Combine(data,"desktop.log"),Caption);
        Close();
    }
    async Task Start(Label loading) {
        loading.Text="映序工坊    正在启动本地服务，首次加载可能需要一些时间…";
        backend.StartInfo = new ProcessStartInfo {
            FileName=Path.Combine(root,"Runtime","python.exe"), Arguments="-I -B -X utf8 -m yingxu_studio.desktop",
            WorkingDirectory=root, CreateNoWindow=true, UseShellExecute=false,
            RedirectStandardOutput=true, RedirectStandardInput=true, RedirectStandardError=true,
            StandardErrorEncoding=Encoding.UTF8, StandardOutputEncoding=Encoding.UTF8
        };
        backend.StartInfo.EnvironmentVariables["YINGXU_STUDIO_DATA"]=data;
        if(workspace!=null) {
            var local=check ? data : workspace;
            string temp=Path.Combine(local,"Temp");
            Directory.CreateDirectory(temp);
            backend.StartInfo.EnvironmentVariables["YINGXU_PROJECT_ROOT"]=Path.Combine(local,"Projects");
            backend.StartInfo.EnvironmentVariables["TEMP"]=temp;
            backend.StartInfo.EnvironmentVariables["TMP"]=temp;
        }
        backend.StartInfo.EnvironmentVariables["PATH"]=Path.Combine(root,"Tools")+";"+Environment.GetEnvironmentVariable("PATH");
        backend.ErrorDataReceived += (s,e) => { if(!String.IsNullOrEmpty(e.Data)) Log(e.Data); };
        backend.Start();
        backend.BeginErrorReadLine();
        string line;
        do { line=await backend.StandardOutput.ReadLineAsync(); } while(line!=null && !line.StartsWith("READY "));
        if(line==null || !Regex.IsMatch(line,@"^READY [0-9]{1,5} [a-f0-9]{64}$")) throw new Exception("本地服务启动失败，请查看日志。");
        origin = "http://127.0.0.1:"+line.Split(' ')[1];
        key = line.Split(' ')[2];
        var pipe=backend.StandardOutput;
        drain=Task.Run(async () => {try {while(await pipe.ReadLineAsync()!=null){}} catch(IOException){} catch(ObjectDisposedException){} });
        backend.Exited += (s,e) => { if(!stopping && IsHandleCreated) BeginInvoke((Action)(()=>Fail(new Exception("本地服务意外退出")))); };
        backend.EnableRaisingEvents=true;
        if(stopping) return;
        loading.Text="映序工坊    正在准备工作台窗口…";
        var env=await CoreWebView2Environment.CreateAsync(null,Path.Combine(data,"WebView"));
        await view.EnsureCoreWebView2Async(env);
        using(var graphics=CreateGraphics()) {
            double scale = Math.Max(1.0, graphics.DpiX / 96.0);
            view.ZoomFactor=Math.Max(0.70, Math.Min(1.0, ClientSize.Width / (1210 * scale)));
        }
        var core = view.CoreWebView2;
        core.Settings.AreDevToolsEnabled=false;
        core.Settings.IsStatusBarEnabled=false;
        core.Settings.IsGeneralAutofillEnabled=false;
        core.Settings.IsPasswordAutosaveEnabled=false;
        core.AddWebResourceRequestedFilter(origin+"/*", CoreWebView2WebResourceContext.All);
        core.WebResourceRequested += (s,e) => {
            if(e.Request.Uri.StartsWith(origin+"/",StringComparison.Ordinal))
                e.Request.Headers.SetHeader("X-YingXu-Session",key);
        };
        core.NavigationStarting += (s,e) => {
            if(!e.Uri.StartsWith(origin+"/",StringComparison.Ordinal)) {
                e.Cancel=true;
                if(e.IsUserInitiated) External(e.Uri);
            }
        };
        core.NewWindowRequested += (s,e)=> {e.Handled=true; if(e.IsUserInitiated) External(e.Uri);};
        core.PermissionRequested += (s,e)=> { e.State=CoreWebView2PermissionState.Deny; };
        core.WebMessageReceived += (s,e) => {
            if(!e.Source.StartsWith(origin+"/",StringComparison.Ordinal) || picker) return;
            try {
                var msg = e.TryGetWebMessageAsString();
                if(Regex.IsMatch(msg,@"^pick:(dir|file):[a-zA-Z0-9,]{0,256}$"))
                    BeginInvoke((Action)(()=>Pick(msg.Split(':'))));
            } catch(Exception ex){Log(ex.Message);}
        };
        await core.AddScriptToExecuteOnDocumentCreatedAsync(@"if (window===top && location.origin==='"+origin+@"') {
            let busy=false;
            window.pywebview={api:{pick_path:(mode,exts)=>new Promise(resolve=>{
                if(busy) return resolve('');
                busy=true;
                const cb=e=>{chrome.webview.removeEventListener('message',cb);busy=false;resolve(e.data);};
                chrome.webview.addEventListener('message',cb);
                const filter=(Array.isArray(exts)?exts:[]).filter(a=>/^[a-zA-Z0-9]+$/.test(a)).join(',').substring(0,256);
                chrome.webview.postMessage('pick:'+(mode==='dir'?'dir':'file')+':'+filter);
            })}};
        }");
        core.Navigate(origin+"/");
    }
    void External(string uri) {
        Uri url;
        if(!check && Uri.TryCreate(uri,UriKind.Absolute,out url) && (url.Scheme=="https" || url.Scheme=="http") && !url.IsLoopback) {
            try {Process.Start(new ProcessStartInfo(url.AbsoluteUri){UseShellExecute=true});} catch(Exception ex){Log(ex.Message);}
        }
    }
    void Pick(string[] args) {
        picker=true;
        string path="";
        try {
            if(args[1]=="dir") {
                using(var dlg=new FolderBrowserDialog{Description="选择工作目录", ShowNewFolderButton=true}) {
                    if(dlg.ShowDialog(this)==DialogResult.OK) path=dlg.SelectedPath;
                }
            } else {
                var parts=args[2].Split(',').Where(x=>x!="").Select(x=>"*."+x);
                var mask=String.Join(";",parts);
                using(var dlg=new OpenFileDialog{Filter=(mask==""?"":"支持的文件|"+mask+"|")+"所有文件|*.*",RestoreDirectory=true}) {
                    if(dlg.ShowDialog(this)==DialogResult.OK) path=dlg.FileName;
                }
            }
        } catch(Exception ex){Log(ex.Message);}
        finally {picker=false; if(!stopping) view.CoreWebView2.PostWebMessageAsString(path);}
    }
    async Task Verify() {
        for(int i=0;i<240;i++) {
            await Task.Delay(250);
            var result=await view.ExecuteScriptAsync(@"JSON.stringify({title:document.title,body:document.body.innerText.slice(0,400),picker:typeof window.pywebview?.api?.pick_path,boot:typeof window.PS?.boot})");
            if(result.Contains("映序工坊") && result.Contains("function") && (result.Contains("中控") || result.Contains("选题"))) {
                Log("桌面自检通过 "+result);
                using(var f=File.Create(Path.Combine(data,"window.png"))) await view.CoreWebView2.CapturePreviewAsync(CoreWebView2CapturePreviewImageFormat.Png,f);
                return;
            }
            if(i==99)Log(result);
        }
        throw new Exception("未看到工作台内容");
    }
    protected override void OnFormClosing(FormClosingEventArgs args) {
        stopping=true;
        view.Dispose();
        try {
            if(!backend.HasExited) {
                backend.StandardInput.Close();
                if(!backend.WaitForExit(5500)) backend.Kill();
            }
        } catch(InvalidOperationException) {}
        if(drain!=null && !drain.IsCompleted) drain.Wait(250);
        backend.Dispose();
        base.OnFormClosing(args);
    }
}