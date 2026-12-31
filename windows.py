import ctypes as C
from ctypes import wintypes as W
from dataclasses import dataclass
from queue import Empty

user = C.WinDLL("user32", use_last_error=True)
kernel = C.WinDLL("kernel32", use_last_error=True)
ALT, F8 = 0x12, 0x77
MODIFIERS = (0x10, 0x11, ALT, 0x5B, 0x5C)
MODIFIER_OPTIONS = (("Ctrl", 2, (0x11,)), ("Alt", 1, (ALT,)),
                    ("Shift", 4, (0x10,)), ("Win", 8, (0x5B, 0x5C)))
KEYS = {f"F{i}": 0x6F + i for i in range(1, 13)}
KEYS.update({"Space": 0x20, **{key: ord(key) for key in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"}})


@dataclass(frozen=True)
class Shortcut:
    modifiers: int = 1
    name: str = "F8"

    def __post_init__(self):
        if type(self.modifiers) is not int or not 1 <= self.modifiers <= 15 or self.name not in KEYS:
            raise ValueError("Choose a modifier and a key")

    @property
    def label(self):
        return " + ".join([label for label, bit, _ in MODIFIER_OPTIONS if self.modifiers & bit] + [self.name])

    def held(self):
        return held(KEYS[self.name]) and all(
            any(held(key) for key in keys) for _, bit, keys in MODIFIER_OPTIONS if self.modifiers & bit
        )


class GuiThreadInfo(C.Structure):
    _fields_ = [
        ("cbSize", W.DWORD), ("flags", W.DWORD), ("active", W.HWND),
        ("focus", W.HWND), ("capture", W.HWND), ("menu", W.HWND),
        ("move_size", W.HWND), ("caret", W.HWND), ("caret_rect", W.RECT),
    ]


class KeyboardInput(C.Structure):
    _fields_ = [
        ("virtual_key", W.WORD), ("scan", W.WORD), ("flags", W.DWORD),
        ("time", W.DWORD), ("extra", C.c_size_t),
    ]


class MouseInput(C.Structure):
    _fields_ = [
        ("x", W.LONG), ("y", W.LONG), ("data", W.DWORD), ("flags", W.DWORD),
        ("time", W.DWORD), ("extra", C.c_size_t),
    ]


class InputData(C.Union):
    _fields_ = [("keyboard", KeyboardInput), ("mouse", MouseInput)]


class Input(C.Structure):
    _fields_ = [("type", W.DWORD), ("data", InputData)]


user.GetForegroundWindow.restype = W.HWND
user.GetGUIThreadInfo.argtypes = [W.DWORD, C.POINTER(GuiThreadInfo)]
user.GetAsyncKeyState.argtypes = [C.c_int]
user.GetAsyncKeyState.restype = C.c_short
user.SendInput.argtypes = [W.UINT, C.POINTER(Input), C.c_int]
user.GetAncestor.argtypes = [W.HWND, W.UINT]
user.GetAncestor.restype = W.HWND
user.GetWindowLongW.argtypes = [W.HWND, C.c_int]
user.SetWindowLongW.argtypes = [W.HWND, C.c_int, W.LONG]
user.ShowWindow.argtypes = [W.HWND, C.c_int]
user.FindWindowW.argtypes = [W.LPCWSTR, W.LPCWSTR]
user.FindWindowW.restype = W.HWND
kernel.CreateMutexW.argtypes = [C.c_void_p, W.BOOL, W.LPCWSTR]
kernel.CreateMutexW.restype = W.HANDLE
kernel.CloseHandle.argtypes = [W.HANDLE]
kernel.GetModuleHandleW.argtypes = [W.LPCWSTR]
kernel.GetModuleHandleW.restype = W.HMODULE
Hook = C.WINFUNCTYPE(C.c_ssize_t, C.c_int, W.WPARAM, W.LPARAM)
user.SetWindowsHookExW.argtypes = [C.c_int, Hook, W.HMODULE, W.DWORD]
user.SetWindowsHookExW.restype = W.HANDLE
user.CallNextHookEx.argtypes = [W.HANDLE, C.c_int, W.WPARAM, W.LPARAM]
user.CallNextHookEx.restype = C.c_ssize_t
user.UnhookWindowsHookEx.argtypes = [W.HANDLE]

PHYSICAL_MODIFIERS = tuple(range(0xA0, 0xA6)) + (0x5B, 0x5C)
MODIFIER_KEYS = {1: (0xA4, 0xA5), 2: (0xA2, 0xA3), 4: (0xA0, 0xA1), 8: (0x5B, 0x5C)}
OWN_INPUT = 0x47544654


class HookKey(C.Structure):
    _fields_ = [("key", W.DWORD), ("scan", W.DWORD), ("flags", W.DWORD),
                ("time", W.DWORD), ("extra", C.c_size_t)]


class InputGuard:
    """Detect outside edits or navigation during a dictation. No input is stored."""
    shortcut = None
    interrupted = False
    available = False
    capture = None

    def __init__(self):
        self.claimed = set()
        self.down = set()

    def arm(self, shortcut):
        modifiers = tuple(key for bit, keys in MODIFIER_KEYS.items() if shortcut.modifiers & bit for key in keys)
        active = [key for key in modifiers if held(key)]
        if not self.available or not held(KEYS[shortcut.name]) or not active:
            return False
        self.interrupted = False
        self.shortcut = shortcut
        self.down = set(active)
        self.down.add(KEYS[shortcut.name])
        self.claimed.update(self.down)
        # Release the chord in Windows once. The hook then watches the physical
        # releases and keeps autorepeat (notably Space) out of the editor.
        inputs = [keyboard_input(0xFF), keyboard_input(0xFF, flags=2),
                  keyboard_input(KEYS[shortcut.name], flags=2)]
        inputs.extend(keyboard_input(key, flags=2) for key in active)
        if send(inputs):
            return True
        self.claimed.clear()
        self.down.clear()
        self.disarm()
        return False

    def shortcut_held(self):
        shortcut = self.shortcut
        return shortcut and KEYS[shortcut.name] in self.down and all(
            any(key in self.down for key in keys)
            for bit, keys in MODIFIER_KEYS.items() if shortcut.modifiers & bit
        )

    def disarm(self):
        self.shortcut = None

    def callbacks(self):
        @Hook
        def keyboard(code, message, data):
            if code >= 0:
                key = HookKey.from_address(data)
                if key.extra != OWN_INPUT:
                    if self.capture is not None and message in (0x100,0x104):
                        name = next((name for name,vk in KEYS.items() if vk==key.key),None)
                        modifiers = sum(bit for _,bit,keys in MODIFIER_OPTIONS if any(held(k) for k in keys))
                        if key.key==27 or (name and modifiers):
                            events = self.capture
                            self.capture = None
                            self.claimed.add(key.key)
                            if events is not None:
                                events.put(("capture",None if key.key==27 else Shortcut(modifiers,name)))
                            return 1
                    if key.key in self.claimed:
                        if message in (0x101, 0x105):
                            self.claimed.discard(key.key)
                            self.down.discard(key.key)
                        return 1
                    if self.shortcut and message in (0x100, 0x104):
                        self.interrupted = True
            return user.CallNextHookEx(None, code, message, data)

        @Hook
        def mouse(code, message, data):
            if code >= 0 and self.shortcut and message in (0x201, 0x204, 0x207, 0x20A, 0x20B, 0x20E):
                self.interrupted = True
            return user.CallNextHookEx(None, code, message, data)

        return keyboard, mouse


def target():
    window = user.GetForegroundWindow()
    info = GuiThreadInfo(cbSize=C.sizeof(GuiThreadInfo))
    user.GetGUIThreadInfo(0, C.byref(info))
    return window, info.focus


def held(key):
    return bool(user.GetAsyncKeyState(key) & 0x8000)


def listen_hotkey(commands, events, guard):
    registration = 1
    active = None
    message = W.MSG()
    keyboard, mouse = guard.callbacks()
    module = kernel.GetModuleHandleW(None)
    hooks = [user.SetWindowsHookExW(13, keyboard, module, 0), user.SetWindowsHookExW(14, mouse, module, 0)]
    guard.available = all(hooks)
    try:
        while True:
            while user.PeekMessageW(C.byref(message), None, 0x0312, 0x0312, 1):
                if active and message.wParam == registration:
                    events.put(("hotkey", (active, target())))
            try:
                shortcut = commands.get(timeout=0.012)
            except Empty:
                continue
            if shortcut is None:
                break
            if shortcut != active:
                next_id = 3 - registration
                if not user.RegisterHotKey(None, next_id, 0x4000 | shortcut.modifiers, KEYS[shortcut.name]):
                    events.put(("shortcut_error", f"{shortcut.label} is already in use or reserved"))
                    continue
                if active:
                    user.UnregisterHotKey(None, registration)
                registration, active = next_id, shortcut
            events.put(("shortcut_set", shortcut))
    finally:
        if active:
            user.UnregisterHotKey(None, registration)
        for hook in hooks:
            if hook:
                user.UnhookWindowsHookEx(hook)


def keyboard_input(key=0, scan=0, flags=0):
    event = Input(type=1)
    extended = int(key in (0xA3, 0xA5, 0x5B, 0x5C))
    event.data.keyboard = KeyboardInput(key, scan, flags | extended, 0, OWN_INPUT)
    return event


def send(inputs):
    if not inputs:
        return True
    batch = (Input * len(inputs))(*inputs)
    return user.SendInput(len(batch), batch, C.sizeof(Input)) == len(batch)


def type_text(text, erase=0):
    inputs = []
    for _ in range(erase):
        inputs.extend((keyboard_input(8), keyboard_input(8, flags=2)))
    encoded = text.encode("utf-16-le")
    for index in range(0, len(encoded), 2):
        unit = int.from_bytes(encoded[index:index + 2], "little")
        inputs.extend((keyboard_input(scan=unit, flags=4), keyboard_input(scan=unit, flags=6)))
    return send(inputs)


def keep_focus(widget):
    window = user.GetAncestor(widget.winfo_id(), 2)
    style = user.GetWindowLongW(window, -20)
    user.SetWindowLongW(window, -20, style | 0x08000000 | 0x80)
    user.ShowWindow(window, 4)
    return window
