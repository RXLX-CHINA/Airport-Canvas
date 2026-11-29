"""macOS integration: user data paths, fonts, native menu roles, Finder file-open and trackpad input.

Every caller guards on sys.platform == 'darwin', so Windows behaviour is unchanged.
"""
import os
import sys
from pathlib import Path

ACTIVE=sys.platform=='darwin'
# Controllers pass Tk-style point sizes tuned for Windows' 96 dpi; macOS lays fonts out at 72 dpi.
FONT_SCALE=96/72
WINDOWS_FAMILIES=('Segoe UI','Microsoft YaHei UI','Microsoft YaHei')


def data_dir():
    """Per-user writable folder. A signed .app bundle must not be written into."""
    return Path.home()/'Library'/'Application Support'/'Airport Canvas'


def error_log():
    folder=Path.home()/'Library'/'Logs'/'Airport Canvas'
    folder.mkdir(parents=True,exist_ok=True)
    return folder/'gui_error.log'


def install_fonts(app):
    from PySide6 import QtGui as G
    family=G.QFontDatabase.systemFont(G.QFontDatabase.SystemFont.GeneralFont).family()
    for name in WINDOWS_FAMILIES:G.QFont.insertSubstitutions(name,[family,'PingFang SC'])
    G.QFont.insertSubstitutions('SimHei',['Heiti SC','PingFang SC'])
    font=G.QFont(family)
    font.setPixelSize(13)
    app.setFont(font)
    if '__compiled__' not in globals():
        # A source run would otherwise show the Python launcher icon in the Dock.
        icon=Path(__file__).with_name('AirportCanvas.png')
        if icon.is_file():app.setWindowIcon(G.QIcon(str(icon)))


def scaled_font(font,points):
    font.setPixelSize(max(1,round(abs(points)*FONT_SCALE)))
    return font


def font_candidates(style):
    fonts=Path('/System/Library/Fonts')
    heavy=[fonts/'STHeiti Medium.ttc'] if style=='hei' else []
    return heavy+[fonts/'PingFang.ttc',fonts/'Hiragino Sans GB.ttc',fonts/'STHeiti Light.ttc',
                  fonts/'Supplemental'/'Arial Unicode.ttf',Path('/Library/Fonts/Arial Unicode.ttf')]


def memory_mib():
    """Resident size from proc_pid_rusage (rusage_info_v0: 16-byte UUID, then 64-bit counters)."""
    import ctypes
    try:
        usage=(ctypes.c_uint64*12)()
        if ctypes.CDLL('/usr/lib/libproc.dylib').proc_pid_rusage(os.getpid(),0,ctypes.byref(usage))==0:
            return usage[8]/2**20
    except (OSError,AttributeError):
        pass
    return None


def work_area(widget):
    area=widget.q.screen().availableGeometry()
    return area.left(),area.top(),area.right()+1,area.bottom()+1


def key_text(portable):
    """'Ctrl+S' -> '⌘S'. Qt's Ctrl modifier is the Command key on macOS."""
    from PySide6 import QtGui as G
    if not portable:return portable
    sequence=G.QKeySequence.fromString(portable,G.QKeySequence.SequenceFormat.PortableText)
    return sequence.toString(G.QKeySequence.SequenceFormat.NativeText) or portable


def hint_text(text):
    """Modifier names inside free-form shortcut hints such as 'Ctrl + click'."""
    return text.replace('Ctrl','⌘').replace('Alt','⌥')


def assign_menu_roles(menubar,quit_captions,about_prefixes):
    """Keep every command in its own menu except Quit and About, which macOS expects in the app menu.

    Qt otherwise guesses from the caption, which differs between the Chinese and English interfaces.
    """
    from PySide6 import QtGui as G
    role=G.QAction.MenuRole
    def visit(menu):
        for action in menu.actions():
            if action.menu() is not None:
                visit(action.menu())
                continue
            caption=action.text().replace('&','').strip()
            if caption in quit_captions:action.setMenuRole(role.QuitRole)
            elif caption.startswith(about_prefixes):action.setMenuRole(role.AboutRole)
            else:action.setMenuRole(role.NoRole)
    visit(menubar)


class FileOpenRelay:
    """Finder delivers double-clicked documents as QFileOpenEvent, not as argv."""
    def __init__(self,application):
        from PySide6 import QtCore as C
        relay=self
        class Filter(C.QObject):
            def eventFilter(self,obj,event):
                if event.type()==C.QEvent.Type.FileOpen and event.file():
                    relay.receive(event.file())
                    return True
                return False
        self.pending=[]
        self.opener=None
        self._filter=Filter(application)
        application.installEventFilter(self._filter)

    def receive(self,filename):
        if self.opener is None:self.pending.append(filename)
        else:self.opener(filename)

    def take(self):
        """Path queued before the main window existed, if any."""
        pending,self.pending=self.pending,[]
        return pending[-1] if pending else None


def pinch_delta(event):
    """Wheel-equivalent delta (120 per notch) for a trackpad pinch, or None for other gestures."""
    from PySide6 import QtCore as C
    if event.gestureType()!=C.Qt.NativeGestureType.ZoomNativeGesture:return None
    return event.value()*120*6


def exit_process(code=0):
    """End the process once the main window has closed, skipping Qt and interpreter teardown.

    Both ways out crash in the app bundle and macOS reports "quit unexpectedly": after Cmd+Q
    QApplication.quit() re-enters NSApplication.terminate, which calls exit() and destroys a
    QGraphicsProxyWidget after its scene; after the close button the event loop returns and the
    last garbage collection of Py_FinalizeEx segfaults. AirportApp.close() has already written
    preferences and cleared the recovery files, so nothing is lost by leaving directly.
    """
    import atexit
    import threading
    try:
        # What finalisation would do first: let a running export and the frame workers finish.
        threading._shutdown()
        atexit._run_exitfuncs()
    except Exception:
        pass
    for stream in (sys.stdout,sys.stderr):
        try:stream.flush()
        except Exception:pass
    os._exit(code or 0)
