from pathlib import Path
import argparse, sys, traceback
from audiosan.server import main, ActiveInstanceError, open_window
from audiosan.core import data_dir

if __name__=='__main__':
    p=argparse.ArgumentParser(); p.add_argument('--data-dir'); p.add_argument('--no-browser',action='store_true'); a=p.parse_args()
    try:
        main(a.data_dir,not a.no_browser)
    except ActiveInstanceError as e:
        if a.no_browser:
            print(str(e),file=sys.stderr); raise SystemExit(2)
        try:
            from tkinter import Tk,messagebox
            r=Tk(); r.withdraw(); r.attributes('-topmost',True)
            if e.url:
                if messagebox.askyesno('Audiosan update - previous session still running',str(e)+'\n\nOpen the existing session so you can exit it safely?'):
                    open_window(e.url)
            else:
                messagebox.showwarning('Audiosan update - library in use',str(e))
            r.destroy()
        except Exception:
            print(str(e),file=sys.stderr); raise SystemExit(2)
    except Exception:
        details=traceback.format_exc(); path=Path(a.data_dir or data_dir()); path.mkdir(parents=True,exist_ok=True); (path/'launch-error.txt').write_text(details,encoding='utf-8')
        if a.no_browser:
            print(details,file=sys.stderr); raise SystemExit(1)
        try:
            from tkinter import Tk,messagebox
            r=Tk(); r.withdraw(); messagebox.showerror('Audiosan could not start',f'Details: {path / "launch-error.txt"}'); r.destroy()
        except Exception: raise
