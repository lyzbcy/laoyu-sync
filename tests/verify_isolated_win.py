"""Opt-in isolated Windows checks: no real profile, registration, network, or sync."""
import ctypes
import os
from pathlib import Path
import subprocess
import sys
import threading
from types import SimpleNamespace
from unittest.mock import Mock, patch
from urllib.parse import urlsplit, parse_qs

import bootstrap
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'core'))
import runtime_policy as rp
import sync_repair
import workarea


def check_budget():
    with subprocess.Popen([sys.executable, '-I', '-B', '-c', 'import sys;sys.stdin.read()'],
                          stdin=subprocess.PIPE, creationflags=subprocess.CREATE_NO_WINDOW) as p:
        job = rp.EngineBudget()
        job.attach(p)
        try:
            assert job.job
            for high in (True, False):
                assert job.apply(high) == high
                info = (ctypes.c_uint32 * 2)()
                assert ctypes.windll.kernel32.QueryInformationJobObject(
                    job.job, 15, ctypes.byref(info), ctypes.sizeof(info), None)
                assert list(info) == ([5, 3500] if high else [0, 0]), list(info)
        finally:
            if job.job:
                ctypes.windll.kernel32.CloseHandle(job.job)
            p.stdin.close()
    print('CPU job cap 35% -> off confirmed by Windows on idle test child')


def check_files():
    root = Path(bootstrap._profile.name).resolve() / 'fixture'
    root.mkdir()
    (root/'.stfolder').mkdir()
    name = '\u4e2d\u6587 + # &.txt'
    file = root / name
    file.write_bytes(b'original')
    f = dict(label='test', id='abc', path=str(root), deviceIDs=['p'],
             devices=[dict(deviceID='p')], pullErrors=1)
    mgr = Mock()
    mgr.status.return_value = dict(folders=[f], devices=[{'id':'p','self':False,'connected':True}],
                                   syncthing={'api_ok':True})
    mgr.folder_error_items.return_value = [dict(path=name, message='sharing violation')]
    mgr.client.get.side_effect = lambda path, **kw: ({'folders':[f]} if path=='/rest/config'
        else {'connections':{'p':{'connected':True}}})
    def scan(url, timeout):
        parts = urlsplit(url)
        assert parts.path == '/rest/db/scan' and parse_qs(parts.query)=={'folder':['abc'],'sub':[name]}
        assert file.read_bytes()==b'original'
        f['pullErrors']=0
    mgr.client.post.side_effect = scan
    k = ctypes.WinDLL('kernel32', use_last_error=True)
    k.CreateFileW.restype = ctypes.c_void_p
    handle = k.CreateFileW(str(file), 0x80000000, 0, None, 3, 0, None)
    assert handle != ctypes.c_void_p(-1).value
    policy = rp.Policy()
    with patch.object(rp.config, 'get', return_value=True), patch.object(rp, 'sample', return_value=10), \
            patch.object(rp.activity, 'user'), patch.object(sync_repair, '_LAST_RETRY', float('-inf')):
        try:
            try:
                file.read_bytes()
            except OSError as exc:
                assert exc.winerror==32 or (exc.winerror is None and exc.errno==13)
            else:
                raise AssertionError('expected sharing violation')
            policy.tick(mgr, 90)
            assert f['pullErrors']==1 and mgr.client.post.call_count==1
            policy.tick(mgr, 100)
            assert mgr.client.post.call_count==1
        finally:
            k.CloseHandle(ctypes.c_void_p(handle))
        with patch.object(sync_repair.time, 'monotonic', return_value=sync_repair._LAST_RETRY+90):
            policy.tick(mgr, 180)
        assert not f['pullErrors'] and mgr.client.post.call_count==2
        policy.tick(mgr, 360)
        assert policy.failures==0 and file.read_bytes()==b'original'
    print('Real lock, cooldown, unlock, file re-read, retry reset passed; simulated scan adapter')


def check_window():
    import clr
    clr.AddReference('System.Windows.Forms')
    clr.AddReference('System.Drawing')
    from System.Windows.Forms import Form, FormWindowState, Screen
    for login in [False, True]:
        form = Form()
        form.ShowInTaskbar=False
        form.SetBounds(-30000, -30000, 9000, 8000)
        assert form.Handle
        exiting = threading.Event()
        try:
            workarea.bind_windows(SimpleNamespace(native=form), exiting, lambda:True, login)
            assert not form.Visible
            if not login:
                assert Screen.FromControl(form).WorkingArea.Contains(form.Bounds)
                form.Close()
            assert not form.IsDisposed and form.WindowState==FormWindowState.Minimized
            exiting.set()
            form.Close()
            assert form.IsDisposed
        finally:
            form.Dispose()
    print('Hidden WinForms bounds, close-minimize, login-minimize, explicit exit passed')


def check_frames():
    import tkinter as tk
    import pet
    root=tk.Tk()
    root.withdraw()
    try:
        for scale in (1.,1.25,1.5,1.75,2.):
            app=object.__new__(pet.PetApp)
            app.root, app.S=root,scale
            app._sprite=app._frame_job=None
            app.canvas=tk.Canvas(root)
            w,h=int(160*scale),int(154*scale)
            app._draw_static(w,h)
            with patch.object(root, 'after', return_value=None):
                for name,fps in pet.SPRITES.items():
                    app._set_sprite(name, 'loop')
                    for i in range(49):
                        with patch.object(pet.time, 'monotonic', return_value=app._started+(i+.3)/fps):
                            app._draw_frame()
                        assert app._frame_index==i
                        x,y,x2,y2=app.canvas.bbox(app.sprite_item)
                        assert 0<=x<x2<=w and 0<=y<y2<=h
            app.canvas.destroy()
    finally:
        root.destroy()
    print('735 withdrawn canvas frames passed')


if __name__=='__main__':
    assert sys.platform=='win32' and __debug__
    for check in [check_budget,check_files,check_window,check_frames]:
        check()
