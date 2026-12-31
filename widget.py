import ctypes
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import queue
import tempfile
import threading
import time
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QTimer
from drawer import Drawer
import sys
import unicodedata

import windows
from PySide6.QtWidgets import QMenu, QSystemTrayIcon
from PySide6.QtGui import QIcon
from translate import translate
import model_setup
import re
from PySide6.QtWidgets import QInputDialog
from PySide6.QtGui import QCursor

HERE = Path(__file__).resolve().parent
ASSETS = HERE if getattr(sys, "frozen", False) else HERE.parent
LOG = Path(tempfile.gettempdir()) / "TinyASR-Voice-Widget.log"
TITLE = "Freezer"
SETTINGS = Path(os.environ["LOCALAPPDATA"]) / "TinyASR Voice Widget" / "settings.json"
STATIC = {
    "/": (HERE / "engine.html", "text/html"),
    "/engine.js": (HERE / "engine.js", "text/javascript"),
    "/pcm.js": (HERE / "pcm.js", "text/javascript"),
}
for directory, names, kind in [
    ("web", ["index.html"], "text/html"),
    ("web", ["tinyasr.wasm", "tinyasr-relaxed.wasm", "tinyasr-mt.wasm", "tinyasr-mt-relaxed.wasm"], "application/wasm"),
    ("models", ["en-ru-uk.tzf.gz", "fa.tzf.gz", "silero_vad.onnx.gz", "tinypar.tpar.gz"], "application/octet-stream"),
]:
    for name in names:
        asset = f"TinyASR/{directory}/{name}"
        STATIC[f"/{asset}"] = (ASSETS / asset, kind)


def load_shortcut():
    try:
        settings = json.loads(SETTINGS.read_text(encoding="utf-8"))
        return windows.Shortcut(settings["modifiers"], settings["key"])
    except (OSError, ValueError, TypeError, KeyError):
        return windows.Shortcut()


def save_shortcut(shortcut, mode, output, model):
    SETTINGS.parent.mkdir(parents=True, exist_ok=True)
    temporary = SETTINGS.with_suffix(".tmp")
    temporary.write_text(json.dumps({"modifiers": shortcut.modifiers, "key": shortcut.name, "mode":mode, "output":output,"model":model}), encoding="utf-8")
    temporary.replace(SETTINGS)


class Assets(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path not in STATIC:
            self.send_error(404)
            return
        path, mime = STATIC[self.path]
        if not path.is_file():
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(path.stat().st_size))
        self.send_header("Cross-Origin-Opener-Policy", "same-origin")
        self.send_header("Cross-Origin-Embedder-Policy", "require-corp")
        self.end_headers()
        with path.open("rb") as source:
            while chunk := source.read(256 * 1024):
                self.wfile.write(chunk)

    def log_message(self, *args):
        pass


def report(error):
    with LOG.open("a", encoding="utf-8") as file:
        file.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {error}\n")


def engine(commands, events):
    try:
        from playwright.sync_api import sync_playwright

        with ThreadingHTTPServer(("127.0.0.1", 0), Assets) as server, sync_playwright() as pw:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            browser = None
            try:
                try:
                    browser = pw.chromium.launch(channel="chrome", args=["--use-fake-ui-for-media-stream"])
                except Exception:
                    browser = pw.chromium.launch(channel="msedge", args=["--use-fake-ui-for-media-stream"])
                url = f"http://127.0.0.1:{server.server_port}"
                page = browser.new_page()
                page.context.grant_permissions(["microphone"], origin=url)
                page.goto(url, wait_until="load")
                page.evaluate("boot()")
                active = False
                previous = ""
                while True:
                    try:
                        command = commands.get(timeout=0.07 if active else None)
                    except queue.Empty:
                        try:
                            partial, level = page.evaluate("[preview(), level]")
                            events.put(("level",level))
                            if partial != previous:
                                events.put(("preview", partial))
                                previous = partial
                        except Exception as error:
                            report(error)
                            try:
                                page.evaluate("finish()")
                            except Exception:
                                pass
                            active = False
                            events.put(("error", "Recognition failed · try again"))
                        continue
                    if command == "exit":
                        break
                    try:
                        if isinstance(command, tuple):
                            mode, output, model = command
                            page.evaluate("selectModel", mode)
                            events.put(("ready", None))
                        elif command == "listen":
                            page.evaluate("listen()")
                            active = True
                            previous = ""
                            events.put(("listening", None))
                        elif command == "finish" and active:
                            active = False
                            original = page.evaluate("finish()")
                            if output != "Off" and original:
                                events.put(("translating", original))
                                try:
                                    translated = translate(ASSETS, original, output, model)
                                    if not translated:
                                        raise ValueError("No translation")
                                except Exception as error:
                                    report(error)
                                    events.put(("error", "Translation failed · copy original"))
                                    continue
                                events.put(("result", translated))
                            else:
                                events.put(("result", original))
                    except Exception as error:
                        report(error)
                        events.put(("error", "Could not read the microphone" if command == "listen" else "Recognition failed · try again"))
            finally:
                if browser:
                    browser.close()
                server.shutdown()
    except Exception as error:
        report(error)
        events.put(("fatal", "Could not start · see log"))
    finally:
        events.put(("closed", None))


class Widget:
    COLORS = {"warm": "#efb071", "ready": "#77ded1", "listen": "#ff878a", "finish": "#efb071", "problem": "#ff878a"}

    def __init__(self):
        self.events, self.commands = queue.Queue(), queue.Queue()
        self.shortcuts = queue.Queue()
        self.state = "warm"
        self.engine_ready = False
        self.fatal_error = False
        self.guard = windows.InputGuard()
        self.typed = ""
        self.delivery_blocked = False
        self.pending_text = None
        self.shortcut = None
        self.preferences = None
        self.original_target = None
        self.last = ""
        self.closing = False
        self.closed = False
        self.root = QApplication([])
        self.root.setQuitOnLastWindowClosed(False)
        try:
            prefs = json.loads(SETTINGS.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            prefs = {}
        self.mode = prefs.get("mode", "Persian")
        self.output = "Off"
        self.model = prefs.get("model",model_setup.MODEL)
        self.requested = prefs.get("output","Off")
        self.install_prompt = False
        self.installing = False
        self.original = ""
        self.hidden = False
        self.ui = Drawer(self,HERE/"freezer.png")
        self.ui.setWindowIcon(QIcon(str(HERE/"freezer.png")))
        self.window = int(self.ui.winId())
        self.choose(self.mode)
        self.ui.show()
        self.tray = QSystemTrayIcon(QIcon(str(HERE/"freezer.png")), self.ui)
        self.tray.setToolTip(TITLE)
        self.menu = QMenu(self.ui)
        for label,event in [("Show Freezer","show"),("Hide widget","hide"),("Settings","preferences"),
                            ("Copy original","original"),("Quit Freezer","quit")]:
            self.menu.addAction(label).triggered.connect(lambda checked=False,name=event:self.events.put((name,None)))
        self.tray.setContextMenu(self.menu)
        self.tray.activated.connect(lambda reason:self.reveal() if reason==QSystemTrayIcon.Trigger else None)
        self.tray.show()
        threading.Thread(target=windows.listen_hotkey, args=(self.shortcuts, self.events, self.guard), daemon=True).start()
        self.shortcuts.put(load_shortcut())
        threading.Thread(target=engine, args=(self.commands, self.events), daemon=True).start()
        QTimer.singleShot(16, self.poll)
        if self.requested != "Off":
            self.set_output(self.requested)

    def choose(self, mode):
        if self.state in ("listen","finish"):
            return
        self.mode = mode if mode in ("Persian","English","Mixed") else "Persian"
        self.engine_ready = False
        self.set_status("warm","Loading "+self.mode+"…")
        self.commands.put((self.mode,self.output,self.model))
        if self.shortcut:
            save_shortcut(self.shortcut,self.mode,self.output,self.model)

    def model_menu(self):
        if self.installing:
            return
        menu = QMenu(self.ui)
        menu.setStyleSheet("QMenu{background:#151D2A;color:white;padding:6px;border:1px solid #495568} QMenu::item{padding:7px 15px} QMenu::item:selected{background:#364761}")
        try:
            local = model_setup.installed()
        except Exception:
            local = []
        options = {}
        for tag in dict.fromkeys(local + [model_setup.MODEL, "gemma3:12b"]):
            title = tag if tag in local else "Get " + tag
            options[menu.addAction(title)] = tag
        menu.addSeparator()
        add = menu.addAction("Add Ollama model…")
        off = menu.addAction("Turn translation off")
        choice = menu.exec(QCursor.pos())
        if not choice:
            return
        if choice == off:
            self.set_output("Off")
            return
        if choice == add:
            tag, ok = QInputDialog.getText(None,"Freezer","Local Ollama model tag, e.g. gemma3:4b")
            if not ok:
                return
            tag = tag.strip().lower()
            if "cloud" in tag or not re.fullmatch(r"[a-z0-9][a-z0-9_.-]*(?:/[a-z0-9][a-z0-9_.-]*)?(?::[a-z0-9][a-z0-9_.-]*)?",tag):
                self.ui.error = "Enter a valid local model tag"
                self.ui.draw()
                return
            if ":" not in tag:
                tag += ":latest"
        else:
            tag = options[choice]
        self.model = tag
        self.output = "Off"
        self.choose(self.mode)
        self.set_output(self.requested if self.requested != "Off" else ("Persian" if self.mode=="English" else "English"))

    def set_output(self, target):
        self.requested = target
        self.install_prompt = False
        if target == "Off":
            self.output = target
            self.ui.error = ""
            self.choose(self.mode)
        elif not self.installing:
            self.prepare_model()

    def prepare_model(self):
        self.installing = True
        self.ui.error = "Checking local model…"
        self.ui.draw()
        threading.Thread(target=model_setup.check,args=(self.events,self.install_prompt,self.model),daemon=True).start()
        self.install_prompt = False

    def hide(self):
        self.close_preferences()
        self.hidden = True
        self.ui.hide()

    def reveal(self):
        self.hidden = False
        self.ui.show()
        self.ui.raise_()

    def set_status(self,state,title):
        self.state = state
        self.ui.message = title
        self.ui.draw()

    def copy_last(self):
        if self.last:
            self.root.clipboard().setText(self.last)

    def dismiss_preview(self):
        if self.state in ("listen", "finish"):
            return
        self.show_text("")
        self.ready_message()

    def open_preferences(self):
        if self.state in ("listen","finish") or self.preferences:
            return
        current = self.shortcut or load_shortcut()
        self.ui.mods, self.ui.key = current.modifiers,current.name
        self.ui.pick = False
        self.ui.error = ""
        self.preferences = True
        self.ui.draw()

    def close_preferences(self):
        self.guard.capture = None
        self.preferences = False
        self.ui.draw()

    def ready_message(self):
        if self.fatal_error:
            self.set_status("problem", "Could not start · see log")
        elif self.engine_ready and self.shortcut:
            self.set_status("ready", f"Hold {self.shortcut.label} to speak")
        elif not self.shortcut:
            self.set_status("problem", "Choose a shortcut")

    def close(self):
        if self.closing:
            return
        self.closing = True
        self.close_preferences()
        self.guard.disarm()
        self.tray.hide()
        self.ui.hide()
        self.shortcuts.put(None)
        self.commands.put("exit")
        QTimer.singleShot(5000, self.root.quit)

    def handle(self, event, value):
        if event == "closed" and self.closing:
            self.closed = True
            self.root.quit()
        if self.closing:
            return
        if event in ("model_ok","model_missing","model_failed","progress"):
            self.installing = event == "progress"
            if self.requested == "Off":
                return
            if event == "model_ok":
                if self.state in ("listen","finish"):
                    QTimer.singleShot(300,lambda:self.events.put(("model_ok",None)))
                    return
                self.ui.error = ""
                self.output = self.requested
                self.choose(self.mode)
            elif event == "progress":
                self.ui.error = value
            else:
                self.install_prompt = True
                self.ui.error = ""
                if event == "model_failed":
                    report(value)
                    self.ui.error = "Setup failed · check Ollama and internet"
            self.ui.draw()
        elif event == "level" and self.state == "listen":
            self.ui.wave(value)
        elif event == "show":
            self.reveal()
        elif event == "hide":
            self.hide()
        elif event == "quit":
            self.close()
        elif event == "preferences":
            self.reveal()
            self.open_preferences()
        elif event == "original" and self.original:
            self.root.clipboard().setText(self.original)
        elif event == "translating":
            self.original = value
            self.set_status("finish","Translating to "+self.output+"…")
        elif event == "capture":
            if value and self.preferences:
                self.shortcuts.put(value)
            self.ui.draw()
        elif event == "shortcut_error":
            if self.preferences:
                self.ui.error = value
                self.ui.draw()
            elif not self.shortcut:
                self.set_status("problem", "Shortcut unavailable · choose another")
        elif event == "shortcut_set":
            self.shortcut = value
            if self.preferences:
                try:
                    save_shortcut(value, self.mode, self.output, self.model)
                except OSError as error:
                    report(error)
                    self.ui.error = "Unable to save"
                    self.ui.draw()
                else:
                    self.close_preferences()
            if self.engine_ready or self.fatal_error:
                self.ready_message()
            else:
                self.set_status("warm", "Loading Persian model…")
        elif event == "ready":
            self.engine_ready = True
            self.ready_message()
        elif event == "hotkey" and self.engine_ready and not self.preferences and self.state in ("ready", "problem"):
            shortcut, target = value
            if shortcut != self.shortcut or not target[0] or target[0] == self.window or not shortcut.held():
                return
            self.original_target = target
            self.typed = ""
            self.pending_text = None
            self.delivery_blocked = not self.guard.arm(shortcut)
            self.show_text("")
            self.set_status("listen", "Opening microphone…")
            self.commands.put("listen")
        elif event == "listening" and self.state == "listen":
            self.set_status("listen", "Listening")
        elif event == "preview" and self.state in ("listen", "finish"):
            self.show_text(value)
            deadline = self.pending_text[0] if self.pending_text else time.monotonic() + 0.18
            if self.output == "Off":
                self.pending_text = (deadline, self.one_line(value))
        elif event == "result":
            self.pending_text = None
            self.last = self.one_line(value)
            if self.output == "Off":
                self.original = self.last

            self.show_text(self.last)
            self.update_target(self.last)
            self.guard.disarm()
            if self.delivery_blocked and self.last:
                self.set_status("ready", "Typing paused · full text in Copy")
            elif self.last:
                self.set_status("ready", f"Typed · {self.shortcut.label}")
            else:
                self.set_status("ready", "No speech detected")
        elif event in ("error", "fatal"):
            self.pending_text = None
            self.guard.disarm()
            if self.ui.preview:
                self.last = self.ui.preview
            self.ui.draw()
            if event == "fatal":
                self.fatal_error = True
                self.engine_ready = False
            self.set_status("problem", value)

    @staticmethod
    def one_line(text):
        return " ".join(line.strip() for line in text.splitlines() if line.strip())

    def update_target(self, text):
        if text == self.typed or self.delivery_blocked:
            return
        if self.guard.interrupted or windows.target() != self.original_target:
            self.delivery_blocked = True
            self.set_status(self.state,"Typing paused · target changed")
            return
        shared = 0
        for before, after in zip(self.typed, text):
            if before != after:
                break
            shared += 1
        removed = self.typed[shared:]
        # Backspace behavior differs for combining characters and joined clusters.
        if any(ord(char) > 0xFFFF or (char != "\u200c" and unicodedata.category(char)[0] in "MC") for char in removed):
            self.delivery_blocked = True
            return
        if windows.type_text(text[shared:], erase=len(removed)):
            self.typed = text
        else:
            self.delivery_blocked = True

    def show_text(self, text):
        self.ui.preview = " ".join(text.splitlines())
        self.ui.draw()

    def poll(self):
        try:
            while True:
                self.handle(*self.events.get_nowait())
        except queue.Empty:
            pass
        if self.closing:
            if not self.closed:
                QTimer.singleShot(25, self.poll)
            return
        if self.state == "listen" and not (
            self.guard.shortcut_held() if self.guard.shortcut else self.shortcut.held()
        ):
            self.set_status("finish", "Finishing…")
            self.commands.put("finish")
        if self.state in ("listen", "finish") and windows.target() != self.original_target:
            self.delivery_blocked = True
        if self.state == "listen" and self.pending_text and time.monotonic() >= self.pending_text[0]:
            _, text = self.pending_text
            self.pending_text = None
            self.update_target(text)
        QTimer.singleShot(16, self.poll)


if __name__ == "__main__":
    lock = windows.kernel.CreateMutexW(None, False, "Local\\TinyASRVoiceWidget")
    if lock and ctypes.get_last_error() != 183:
        try:
            widget = Widget()
            widget.root.exec()
        except Exception as error:
            report(error)
            windows.user.MessageBoxW(None, f"Freezer could not open.\n\n{error}\n\nLog: {LOG}", TITLE, 0x10)
        finally:
            windows.kernel.CloseHandle(lock)
    elif lock:
        window = windows.user.FindWindowW(None, TITLE)
        if window:
            windows.user.ShowWindow(window, 4)
        else:
            windows.user.MessageBoxW(None, "Close the earlier TinyASR widget, then reopen Freezer.", TITLE, 0x40)
        windows.kernel.CloseHandle(lock)
