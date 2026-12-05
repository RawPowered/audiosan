"""Per-user graphical installer. Does not modify the existing Qwen environment."""
from pathlib import Path
import json, os, shutil, subprocess, sys, threading, tkinter as tk, traceback
from tkinter import filedialog, messagebox, ttk
from audiosan import __version__
SOURCE=Path(__file__).resolve().parent
DEFAULT=Path(os.environ.get('LOCALAPPDATA',Path.home()))/'Audiosan'
NO_WINDOW=getattr(subprocess,'CREATE_NO_WINDOW',0)

BG='#191c22'; PANEL='#23272e'; LINE='#3b414a'; TEXT='#eef1f5'; MUTED='#aeb6c3'; GOLD='#e6ba79'

def python_gui():
    exe=Path(sys.executable)
    if os.name=='nt' and exe.name.lower()!='pythonw.exe':
        cand=exe.with_name('pythonw.exe')
        if cand.is_file(): exe=cand
    return exe

def shortcut(target,install,desktop):
    if os.name!='nt': return 'Shortcuts are Windows-only.'
    script='''$ErrorActionPreference='Stop'
$w=New-Object -ComObject WScript.Shell
$start=Join-Path ([Environment]::GetFolderPath('Programs')) 'Audiosan'
New-Item -ItemType Directory -Force -Path $start | Out-Null
$links=@((Join-Path $start 'Audiosan.lnk'))
if ($env:AUDIOSAN_DESKTOP -eq '1') {$links+=Join-Path ([Environment]::GetFolderPath('Desktop')) 'Audiosan.lnk'}
foreach ($p in $links) {$s=$w.CreateShortcut($p);$s.TargetPath=$env:AUDIOSAN_PYTHON;$s.Arguments='"'+(Join-Path $env:AUDIOSAN_INSTALL 'launch.py')+'"';$s.WorkingDirectory=$env:AUDIOSAN_INSTALL;$s.Description='Audiosan Local Audiobook Studio';$s.Save()}
'''
    r=subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',script],env=os.environ|{'AUDIOSAN_PYTHON':str(target),'AUDIOSAN_INSTALL':str(install),'AUDIOSAN_DESKTOP':'1' if desktop else '0'},capture_output=True,text=True,timeout=40,creationflags=NO_WINDOW)
    if r.returncode: return 'Installation succeeded, but shortcut creation failed. Use Run_Audiosan.cmd in the installed folder.'
    return 'Start menu shortcut created.'+(' Desktop shortcut created.' if desktop else '')

def install_to(root,desktop=True):
    root=Path(root).expanduser().resolve(); dest=root/('app-'+__version__)
    if dest==SOURCE or root.is_relative_to(SOURCE): raise ValueError('Choose an installation folder outside the extracted source package.')
    root.mkdir(parents=True,exist_ok=True)
    # Install side by side, never replace another version or the user's library.
    if not dest.exists():
        tmp=root/('.stage-'+os.urandom(6).hex()); tmp.mkdir()
        try:
            shutil.copytree(SOURCE/'audiosan',tmp/'audiosan',ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
            for name in ['launch.py','Run_Audiosan.cmd','README.md','START_HERE.txt','LICENSE']:
                if (SOURCE/name).exists(): shutil.copy2(SOURCE/name,tmp/name)
            if not (tmp/'audiosan'/'web'/'index.html').is_file() or not (tmp/'launch.py').is_file(): raise RuntimeError('Installation files are incomplete.')
            os.replace(tmp,dest)
        finally:
            if tmp.exists(): shutil.rmtree(tmp,ignore_errors=True)
    elif not (dest/'launch.py').is_file() or not (dest/'audiosan'/'web'/'index.html').is_file(): raise ValueError('Existing version folder is incomplete. Choose a different installation directory.')
    return dest,shortcut(python_gui(),dest,desktop)

class Installer:
    def __init__(self,root):
        self.root=root;root.title('Audiosan | Windows setup');root.geometry('680x555');root.minsize(600,500);root.configure(bg=BG)
        root.option_add('*Font',('Segoe UI',11));self.path=tk.StringVar(value=str(DEFAULT));self.desktop=tk.BooleanVar(value=True);self.status=tk.StringVar(value='Ready to install. No administrator rights required.');self.dest=None;self.running=False
        top=tk.Frame(root,bg=BG);top.pack(fill='x',padx=30,pady=(26,14))
        logo=tk.Canvas(top,width=48,height=48,bg=PANEL,highlightthickness=0);logo.pack(side='left',padx=(0,14))
        for i,h in enumerate([10,20,32,38,29,19,9]): logo.create_line(8+i*5.4,24-h/2,8+i*5.4,24+h/2,width=3,fill=GOLD,capstyle='round')
        names=tk.Frame(top,bg=BG);names.pack(side='left');tk.Label(names,text='AUDIOSAN',bg=BG,fg=TEXT,font=('Segoe UI Semibold',18)).pack(anchor='w');tk.Label(names,text='LOCAL AUDIOBOOK STUDIO  |  '+__version__,bg=BG,fg=MUTED,font=('Segoe UI',9)).pack(anchor='w')
        body=tk.Frame(root,bg=PANEL,highlightbackground=LINE,highlightthickness=1);body.pack(fill='both',expand=True,padx=30,pady=(0,14))
        inner=tk.Frame(body,bg=PANEL);inner.pack(fill='both',expand=True,padx=21,pady=18)
        tk.Label(inner,text='Install Audiosan',font=('Segoe UI Semibold',22),bg=PANEL,fg=TEXT).pack(anchor='w')
        tk.Label(inner,text='A private local workspace for manuscript import, neural narration, editing and audiobook mastering.',bg=PANEL,fg=MUTED,wraplength=525,justify='left').pack(anchor='w',pady=(6,18))
        tk.Label(inner,text='Application installation folder',bg=PANEL,fg=TEXT,font=('Segoe UI Semibold',10)).pack(anchor='w')
        row=tk.Frame(inner,bg=PANEL);row.pack(fill='x',pady=(6,12));entry=tk.Entry(row,textvariable=self.path,bg=BG,fg=TEXT,insertbackground=TEXT,relief='flat',highlightthickness=1,highlightbackground=LINE);entry.pack(side='left',fill='x',expand=True,ipady=7);self.btn(row,'Browse',self.choose,False).pack(side='right',padx=(7,0))
        tk.Checkbutton(inner,text='Create a desktop shortcut',variable=self.desktop,bg=PANEL,fg=TEXT,activebackground=PANEL,activeforeground=TEXT,selectcolor=BG,anchor='w').pack(anchor='w')
        tk.Label(inner,text='Your existing Qwen Python environment, model files and projects are not replaced. The Studio will guide you through connecting Qwen after installation.',bg=PANEL,fg=MUTED,wraplength=525,justify='left',font=('Segoe UI',10)).pack(anchor='w',pady=(12,10))
        tk.Label(inner,textvariable=self.status,bg=PANEL,fg=GOLD,wraplength=525,justify='left',font=('Segoe UI',10)).pack(anchor='w',pady=(5,0));self.bar=ttk.Progressbar(inner,mode='indeterminate');self.bar.pack(fill='x',pady=(7,0));self.bar.pack_forget()
        footer=tk.Frame(root,bg=BG);footer.pack(fill='x',padx=30,pady=(0,22));self.portable=self.btn(footer,'Run without installing',self.run_portable,False);self.portable.pack(side='left');self.install=self.btn(footer,'Install & launch',self.start,True);self.install.pack(side='right');root.protocol('WM_DELETE_WINDOW',self.close)
    def btn(self,parent,text,cmd,primary):
        return tk.Button(parent,text=text,command=cmd,bg=GOLD if primary else PANEL,fg='#241d15' if primary else TEXT,activebackground='#f0c891' if primary else '#313742',activeforeground='#241d15' if primary else TEXT,relief='flat',cursor='hand2',font=('Segoe UI Semibold',11),padx=14,pady=8)
    def choose(self):
        path=filedialog.askdirectory(initialdir=self.path.get() if Path(self.path.get()).exists() else str(Path.home()),title='Choose installation directory')
        if path:self.path.set(path)
    def start(self):
        if self.running:return
        self.running=True;self.install.config(state='disabled');self.portable.config(state='disabled');self.status.set('Copying application files and creating shortcuts…');self.bar.pack(fill='x',pady=(7,0));self.bar.start(15);path=self.path.get();desktop=self.desktop.get()
        def run():
            try: dest,note=install_to(path,desktop);self.root.after(0,lambda:self.complete(dest,note))
            except Exception as e:
                msg=str(e);self.root.after(0,lambda:self.failed(msg))
        threading.Thread(target=run,daemon=True).start()
    def failed(self,message):self.running=False;self.bar.stop();self.bar.pack_forget();self.install.config(state='normal');self.portable.config(state='normal');self.status.set('Setup did not complete. '+message);messagebox.showerror('Audiosan setup',message,parent=self.root)
    def complete(self,dest,note):
        self.running=False;self.bar.stop();self.bar.pack_forget();self.dest=dest;self.status.set('Installed. '+note);self.install.config(text='Launch Audiosan',state='normal',command=lambda:self.launch(dest));self.portable.config(state='normal');self.launch(dest)
    def launch(self,dest):
        try:
            subprocess.Popen([str(python_gui()),str(dest/'launch.py')],cwd=dest,creationflags=NO_WINDOW);self.root.destroy()
        except Exception as e:self.failed('Unable to start the studio: '+str(e))
    def run_portable(self):self.launch(SOURCE)
    def close(self):
        if not self.running:self.root.destroy()

if __name__=='__main__':
    root=tk.Tk();Installer(root);root.mainloop()
