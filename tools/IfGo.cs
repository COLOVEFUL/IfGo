// Windows 版只装载已握手的本机页面。所有业务命令仍走原有同源协议。
using System;
using System.Drawing;
using System.IO;
using System.Diagnostics;
using System.Text;
using System.Security.Cryptography;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;
using System.Reflection;

[assembly:AssemblyTitle("如弈 · IfGo")]
[assembly:AssemblyVersion("0.3.0.0")]
[assembly:AssemblyProduct("IfGo")]

sealed class IfGo : Form {
    const string AppTitle = "如弈 · IfGo    0.3.0";
    static readonly string root = AppDomain.CurrentDomain.BaseDirectory;
    readonly bool zh = System.Globalization.CultureInfo.CurrentUICulture.TwoLetterISOLanguageName=="zh";
    readonly string url;
    readonly bool smoke;
    readonly int port;
    readonly WebView2 view = new WebView2();
    readonly ToolStrip header = new ToolStrip();
    readonly ToolStripButton check = new ToolStripButton();
    readonly ToolStripButton automatic = new ToolStripButton();
    readonly ToolStripButton upgrade = new ToolStripButton();
    readonly ToolStripLabel state = new ToolStripLabel();
    readonly Timer deadline = new Timer();
    Process service;
    string home, readyPath, readyExeHash, readyManifestHash;
    bool owner, ready, leaving, finished, external, switching, applyAfterClose;
    int result = 0;

    string T(string a,string b) {return zh?a:b;}
    [STAThread]
    static int Main(string[] args) {
        if(args.Length==1 && args[0]=="--verify-install"){
            try{return VerifyInstall();}catch{return 4;}
        }
        int port=8920;
        bool smoke=false;
        for (int i=0;i<args.Length;i++) {
            if(args[i]=="--port" && i+1<args.Length && int.TryParse(args[++i],out port)) continue;
            if(args[i]=="--smoke") smoke=true;
            else return 2;
        }
        if(port<1 || port>65535 || (smoke && (port==8900 || port==8920 ||
            String.IsNullOrEmpty(Environment.GetEnvironmentVariable("IFGO_HOME"))))) return 2;
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        using (IfGo window=new IfGo(port,smoke)){
            Application.Run(window);
            return window.result;
        }
    }
    IfGo(int chosen,bool testing){
        port=chosen; smoke=testing;
        url="http://127.0.0.1:"+port+"/";
        Text=AppTitle;
        StartPosition=FormStartPosition.CenterScreen;
        MinimumSize=new Size(560,520);
        Size=new Size(Math.Min(1400,Screen.PrimaryScreen.WorkingArea.Width),Math.Min(940,Screen.PrimaryScreen.WorkingArea.Height));
        if(smoke){ ShowInTaskbar=false; Opacity=0; }
        BackColor=Color.FromArgb(248,245,236);
        header.GripStyle=ToolStripGripStyle.Hidden;
        header.RenderMode=ToolStripRenderMode.System;
        header.Padding=new Padding(9,4,9,4);
        header.BackColor=Color.FromArgb(232,240,232);
        header.ForeColor=Color.FromArgb(24,70,53);
        check.Text=T("检查更新","Check for updates");
        automatic.Text=T("自动下载并安装","Auto-install updates");
        automatic.ToolTipText=T("启动时检查 GitHub 正式版，保留当前文件夹","Check GitHub stable releases at launch. Keep this folder.");
        automatic.CheckOnClick=true;
        upgrade.Text=T("启动新版","Start new version");
        upgrade.Visible=false;
        state.Text=T("正在校验本机文件…","Checking local files…");
        check.Enabled=automatic.Enabled=false;
        header.Items.AddRange(new ToolStripItem[]{check,automatic,upgrade,new ToolStripSeparator(),state});
        view.Dock=DockStyle.Fill;
        Controls.Add(view);
        Controls.Add(header);
        check.Click+=async (s,e)=>await UpdatePackage();
        automatic.Click+=(s,e)=>{
            try{
                string marker=Path.Combine(home,"auto-update.enabled");
                if(automatic.Checked) File.WriteAllText(marker,"1");
                else File.Delete(marker);
            }catch{
                automatic.Checked=!automatic.Checked;
                state.Text=T("偏好未保存","Could not save preference");
            }
        };
        upgrade.Click+=(s,e)=>{
            if(!owner){
                Process.Start("explorer.exe","\""+readyPath+"\"");
                return;
            }
            switching=true;
            Close();
            if(!leaving) switching=false;
        };
        Shown+=(s,e)=>StartLocal();
        FormClosing+=OnClosingWindow;
        deadline.Interval=90000;
        deadline.Tick+=(s,e)=>{deadline.Stop(); Fail("WebView2 smoke timeout");};
        if(smoke) deadline.Start();
    }
    static int VerifyInstall(){
        if(!Environment.Is64BitProcess) return 5;
        // BOOT_FILES
        using(Process worker=Python("--verify")){
            worker.Start();
            worker.BeginErrorReadLine();worker.BeginOutputReadLine();
            if(!worker.WaitForExit(45000) || worker.ExitCode!=0) return 5;
        }
        using(Stream output=Console.OpenStandardOutput()){
            byte[] success=Encoding.ASCII.GetBytes("IFGO-CHECKED");
            output.Write(success,0,success.Length);
        }
        return 0;
    }
    static string Digest(string file){
        using(SHA256 alg=SHA256.Create())
        using(FileStream stream=File.OpenRead(file))
            return BitConverter.ToString(alg.ComputeHash(stream)).Replace("-","").ToLowerInvariant();
    }
    static bool Matches(string file,string digest){return Digest(Path.Combine(root,file))==digest;}
    static Process Python(string flags){
        if(!Matches(@"runtime\python.exe","@PY_HASH@") || !Matches(@"tools\launch.py","@LAUNCH_HASH@"))
            throw new InvalidDataException("启动文件已改变 / Launcher files have changed");
        ProcessStartInfo info=new ProcessStartInfo(Path.Combine(root,@"runtime\python.exe"),
            @"-I -B -X utf8 tools\launch.py --offline "+flags);
        info.WorkingDirectory=root;
        info.CreateNoWindow=true;
        info.UseShellExecute=false;
        info.RedirectStandardInput=info.RedirectStandardOutput=info.RedirectStandardError=true;
        info.StandardOutputEncoding=info.StandardErrorEncoding=Encoding.UTF8;
        return new Process{ StartInfo=info };
    }
    void Post(Action a){
        if(!IsDisposed && IsHandleCreated) try { BeginInvoke(a); }catch(InvalidOperationException){}
    }
    void StartLocal(){
        try{
            service=Python("--desktop --port "+port);
            string detail="";
            service.OutputDataReceived+=(s,e)=>{
                string line=e.Data;
                if(line==null) return;
                if(line.StartsWith("IFGO-HOME=")) home=line.Substring("IFGO-HOME=".Length);
                if(line.StartsWith("IFGO-READY=")){
                    owner=line=="IFGO-READY=owned";
                    ready=true;
                    Post(ShowBoard);
                }
                if(line.StartsWith("IFGO-CONFIRM="))
                    Post(()=>ConfirmClose(line.Substring("IFGO-CONFIRM=".Length)));
                if(line=="IFGO-CLOSE-STALE") Post(()=>{
                    leaving=switching=applyAfterClose=false;
                    state.Text=T("棋局已变化，请重新确认。","The game changed. Please confirm again.");
                });
                if(line=="IFGO-CLOSE-FAILED") Post(()=>{
                    leaving=switching=applyAfterClose=false;
                    state.Text=T("保存退出失败，请检查磁盘，棋局仍在运行。","Save failed. Check disk space. The session is still running.");
                });
            };
            service.ErrorDataReceived+=(s,e)=>{if(!String.IsNullOrWhiteSpace(e.Data)) detail=e.Data;};
            service.Start();
            service.BeginOutputReadLine();
            service.BeginErrorReadLine();
            Task.Run(()=>{
                service.WaitForExit();
                Post(()=>{
                    if(!ready){ Fail(T("未能启动本机服务。","Local service failed to start. ")+detail);return; }
                    if(!owner) return;
                    finished=true;
                    if(service.ExitCode!=0) { Fail(detail); return; }
                    if(applyAfterClose && readyPath!=null) {
                        try{Process.Start(Path.Combine(readyPath,"IfGo.exe"),"--port "+port);}
                        catch(Exception e){Fail(e.Message);return;}
                    }
                    Close();
                });
            });
        }catch(Exception e){Fail(e.Message);}
    }
    bool Local(string uri){
        Uri dest;
        return Uri.TryCreate(uri,UriKind.Absolute,out dest) && dest.GetLeftPart(UriPartial.Authority)==url.TrimEnd('/');
    }
    async void ShowBoard(){
        try{
            if(finished) return;
            state.Text=owner?T("本机对局","Local game"):T("复用已运行的服务","Using existing service");
            check.Enabled=automatic.Enabled=true;
            automatic.Checked=File.Exists(Path.Combine(home,"auto-update.enabled"));
            if(!smoke && automatic.Checked) { var pending=UpdatePackage(); }
            CoreWebView2Environment env=await CoreWebView2Environment.CreateAsync(null,Path.Combine(home,"WebView2"));
            await view.EnsureCoreWebView2Async(env);
            CoreWebView2 web=view.CoreWebView2;
            web.Settings.AreHostObjectsAllowed=false;
            web.Settings.IsWebMessageEnabled=false;
            web.Settings.AreDevToolsEnabled=false;
            web.Settings.AreDefaultContextMenusEnabled=false;
            web.NavigationStarting+=(s,e)=>{if(!Local(e.Uri)) e.Cancel=true;};
            web.NewWindowRequested+=(s,e)=>{e.Handled=true;};
            web.PermissionRequested+=(s,e)=>{e.State=CoreWebView2PermissionState.Deny;};
            web.AddWebResourceRequestedFilter("*",CoreWebView2WebResourceContext.All);
            web.WebResourceRequested+=(s,e)=>{
                string address=e.Request.Uri;
                if(!Local(address) && !address.StartsWith("blob:"+url) && !address.StartsWith("data:"))
                    e.Response=env.CreateWebResourceResponse(null,403,"Blocked","");
            };
            web.NavigationCompleted+=async (s,e)=>{
                if(!e.IsSuccess && !leaving){Fallback();return;}
                if(!smoke) return;
                for(int i=0;i<100 && !leaving;i++){
                    if(await web.ExecuteScriptAsync("!!document.querySelector('#card-pvp')")=="true"){
                        deadline.Stop();
                        Close();
                        return;
                    }
                    await Task.Delay(250);
                }
                Fail("Desktop did not display the IfGo desk");
            };
            web.Navigate(url);
        }catch(Exception e){
            if(smoke){Fail(e.Message);return;}
            Fallback();
        }
    }
    void Fallback(){
        if(smoke){Fail("WebView2 failed");return;}
        if(external || finished) return;
        external=true;
        try{
            Process.Start(url);
            state.Text=T("已改用浏览器。请从棋桌保存退出。","Opened browser. Save and exit from the desk.");
            // 后备浏览器仍在使用服务，不能跟随窗口关闭而中断对局。
            Hide();
            if(!owner) Close();
        }catch(Exception e){external=false;Fail(e.Message);}
    }
    void OnClosingWindow(object sender,FormClosingEventArgs e){
        if(finished || (ready && !owner)) return;
        e.Cancel=true;
        if(!ready || leaving) return;
        leaving=true;
        state.Text=T("正在核对棋局…","Checking the game…");
        ControlLine("PREPARE");
    }
    void ControlLine(string command){
        try{service.StandardInput.WriteLine(command);service.StandardInput.Flush();}
        catch{leaving=switching=applyAfterClose=false;state.Text=T("请从棋桌退出","Exit from the game desk");}
    }
    bool VerifyNext(){
        try{
            string exe=Path.Combine(readyPath,"IfGo.exe");
            if(Digest(exe)!=readyExeHash || Digest(Path.Combine(readyPath,"manifest.json"))!=readyManifestHash) return false;
            ProcessStartInfo info=new ProcessStartInfo(exe,"--verify-install");
            info.WorkingDirectory=readyPath; info.UseShellExecute=false;
            info.CreateNoWindow=true; info.RedirectStandardOutput=true;
            using(Process probe=Process.Start(info)){
                if(!probe.WaitForExit(60000)) return false;
                return probe.ExitCode==0 && probe.StandardOutput.ReadToEnd()=="IFGO-CHECKED";
            }
        }catch{return false;}
    }
    async void ConfirmClose(string revision){
        if(!leaving || finished || !owner) return;
        if(!smoke && MessageBox.Show(this,T("保存当前棋局并退出本机服务？","Save the game and exit this local service?"),
            Text,MessageBoxButtons.OKCancel,MessageBoxIcon.Question)!=DialogResult.OK){
            leaving=switching=false;
            state.Text=T("本机对局","Local game");
            return;
        }
        if(finished) return;
        if(switching){
            state.Text=T("正在核对新版…","Checking the installed version…");
            check.Enabled=upgrade.Enabled=false;
            bool valid=await Task.Run(()=>VerifyNext());
            if(finished) return;
            check.Enabled=upgrade.Enabled=true;
            if(!valid){
                leaving=switching=applyAfterClose=false;upgrade.Visible=false;
                state.Text=T("新版校验失败，保留当前棋局","New version failed verification. Game kept open.");
                return;
            }
        }
        applyAfterClose=switching;
        state.Text=T("正在保存…","Saving…");
        ControlLine("EXIT "+revision);
    }
    void Fail(string message){
        result=1;
        if(!smoke) MessageBox.Show(this,message,AppTitle,MessageBoxButtons.OK,MessageBoxIcon.Warning);
        else if(home!=null) File.WriteAllText(Path.Combine(home,"desktop-test-error.txt"),message);
        if(!ready || finished || !owner){finished=true;Close();}
        else if(!leaving) Close();
    }
    async Task UpdatePackage(){
        check.Enabled=false;
        upgrade.Visible=false;
        state.Text=T("正在检查 GitHub 正式版…","Checking stable GitHub releases…");
        try{
            string path=await Task.Run(()=>{
                string installed=null;
                using(Process worker=Python("--update")){
                    worker.OutputDataReceived+=(s,e)=>{
                        if(e.Data!=null && e.Data.StartsWith("IFGO-INSTALLED="))
                            installed=e.Data.Substring("IFGO-INSTALLED=".Length);
                    };
                    worker.ErrorDataReceived+=(s,e)=>{};
                    worker.Start();worker.BeginErrorReadLine();worker.BeginOutputReadLine();
                    worker.WaitForExit();
                    if(worker.ExitCode!=0 || installed==null) throw new IOException();
                }
                return installed;
            });
            if(path.Length==0) state.Text=T("已是最新正式版","Up to date");
            else{
                readyExeHash=Digest(Path.Combine(path,"IfGo.exe"));
                readyManifestHash=Digest(Path.Combine(path,"manifest.json"));
                readyPath=path;
                upgrade.Text=owner?T("启动新版","Start new version"):T("打开新版目录","Show new folder");
                upgrade.Visible=true;
                state.Text=T("新版已独立安装，旧版保留","Installed alongside this version");
            }
        }catch{
            state.Text=T("更新未完成，请检查网络、磁盘或发行包","Update failed. Check network, storage or release.");
        }finally{check.Enabled=true;}
    }
}
