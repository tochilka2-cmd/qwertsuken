"""Живой тест Linux-версии во вложенном экране: python3 tests/live/run.py [повторов]

Xephyr :A (в нём XTest = «пальцы») -> Xephyr :B, где это уже настоящая физическая
клавиатура, отличимая от ввода самой программы. Рабочий стол не затрагивается.
Нажатия перекрываются, как у живого человека. Нужен пакет xserver-xephyr. Ключи: --chrome — печатать в Chrome, --keep — сохранить журнал.
"""
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, ROOT)
A, B = ":71", ":72"
PAUSE, BACKSPACE = "|", "<"
PHRASES = [      # (что нажимают в английской раскладке, что должно получиться)
    ("ghbdtn rfr ltkf z yt pyf. xnj ltkfnm ", "привет как дела я не знаю что делать "),
    ("Ghbdtn lheu Rfr ltkf ", "Привет друг Как дела "),
    ("hello ghbdtn world gjrf ", "hello привет world пока "),
    ("vs yt pyftv ;t ult ", "мы не знаем же где "),
    ("@ |lheu ", "@ друг "),                         # отмена, дальше сразу следующее слово
    ("@ |||", "@ "),                                 # отмена, повтор, отмена
    ("ghbdtn rfn<r ltkf ", "привет как дела "),      # Backspace во время исправления
    ("ghdbtn lheu ", "привет друг "),                # опечатка вместе с раскладкой
]
# «@» — каждый раз новое слово: отменённое программа запоминает и больше не исправляет
WORDS = ("стол окно вода нога рука дорога город школа книга лампа машина улица погода работа "
         "кошка собака дерево солнце молоко хлеб сахар чашка ложка тарелка бумага ручка "
         "неделя месяц утро вечер").split()


def focus(name):
    """Отдать клавиатуру единственному окну экрана (оконного менеджера там нет)."""
    from Xlib import X, display
    d = display.Display(name)
    for w in d.screen().root.query_tree().children:
        if w.get_attributes().map_state == X.IsViewable and w.get_geometry().width > 100:
            w.set_input_focus(X.RevertToParent, X.CurrentTime)
    d.sync()
    d.close()


def main():
    repeats = int(sys.argv[1]) if len(sys.argv) > 1 else 3
    procs, tmp = [], tempfile.mkdtemp(prefix="qw-live-")
    base = {k: v for k, v in os.environ.items() if k not in ("GTK_IM_MODULE", "XDG_CURRENT_DESKTOP")}
    base.update(GTK_IM_MODULE="gtk-im-context-simple", NO_AT_BRIDGE="1")

    def spawn(cmd, disp, **kw):
        p = subprocess.Popen(cmd, env={**base, "DISPLAY": disp, **kw.pop("env", {})},
                             cwd=ROOT, stderr=subprocess.STDOUT, **kw)
        procs.append(p)
        return p

    bad = total = 0
    try:
        null = open(os.devnull, "w")
        host = subprocess.run(["xdotool", "getactivewindow"], capture_output=True, text=True).stdout.strip()
        spawn(["Xephyr", A, "-screen", "960x260", "-ac", "-no-host-grab", "-noreset", "-title", "qwertsuken-test"], os.environ["DISPLAY"], stdout=null)
        time.sleep(1.5)
        if host:                      # не отбирать клавиатуру у человека
            subprocess.run(["xdotool", "windowactivate", host])
        spawn(["Xephyr", B, "-screen", "960x260", "-ac", "-no-host-grab", "-noreset"], A, stdout=null)
        time.sleep(1.5)
        subprocess.run(["setxkbmap", "-display", B, "us,ru,ua,us"])
        out = os.path.join(tmp, "out.txt")
        chrome = "--chrome" in sys.argv      # поле ввода в Chromium (как в Electron-программах)
        if chrome:
            page = os.path.join(tmp, "page.html")
            with open(page, "w") as f:
                f.write("<textarea autofocus style='width:90%;height:90px' "
                        "oninput='document.title=JSON.stringify(this.value)'></textarea>")
            spawn(["google-chrome", "--user-data-dir=" + tmp + "/chrome", "--no-first-run", "--disable-sync",
                   "--no-default-browser-check", "--disable-background-networking", "--window-size=940,250",
                   "--window-position=0,0", "--password-store=basic", "--app=file://" + page], B, stdout=null)
            time.sleep(5)
        else:
            spawn([sys.executable, "tests/live/window.py", out], B)

        def read():
            if not chrome:
                return open(out).read()
            from Xlib import display
            d = display.Display(B)
            try:
                for w in d.screen().root.query_tree().children:
                    t = w.get_full_property(d.intern_atom("_NET_WM_NAME"), 0)
                    t = t.value.decode() if t and isinstance(t.value, bytes) else ""
                    if t.startswith('"'):
                        return json.loads(t)
                return ""
            finally:
                d.close()
        time.sleep(1.5)
        focus(A)
        focus(B)
        cfg = os.path.join(tmp, "cfg", "qwertsuken")
        os.makedirs(cfg)
        with open(os.path.join(cfg, "config.json"), "w") as f:
            f.write('{"clip_history": false, "stop_ibus": false}')
        dirs = {"XDG_CONFIG_HOME": tmp + "/cfg", "XDG_DATA_HOME": tmp + "/data",
                "XDG_CACHE_HOME": tmp + "/cache", "XDG_RUNTIME_DIR": tmp}
        os.makedirs(tmp + "/cache")
        log = open(os.path.join(tmp, "daemon.log"), "w")
        # Cinnamon переключает раскладку не сразу — изображаем ту же задержку
        slow = ("import sys, time; from qwertsuken.x11 import Output; f = Output.request_group\n"
                "def g(self, group): time.sleep(0.05); f(self, group)\n"
                "Output.request_group = g; sys.argv = ['q', '--no-tray', '--debug']\n"
                "from qwertsuken.app_linux import main; main()")
        spawn([sys.executable, "-u", "-c", slow], B, env=dirs, stdout=log)
        for _ in range(100):               # словари грузятся несколько секунд
            time.sleep(0.2)
            if "раскладки" in open(log.name).read():
                break
        time.sleep(1)

        os.environ["DISPLAY"] = A
        from qwertsuken.keymap import Keymap
        from qwertsuken.x11 import Output
        km, fingers = Keymap("us,ru,ua,us"), Output()
        os.environ["DISPLAY"] = B
        target = Output()
        SHIFT, rnd = 50, random.Random(1)

        def type_text(text, delay):
            """Нажатие каждые ~delay с; клавиша держится дольше — нажатия перекрываются."""
            ev, t, last = [], 0.0, None
            for ch in text:
                kc, sh = {" ": (65, False), PAUSE: (127, False), BACKSPACE: (22, False)}.get(ch) \
                    or km.key_for(ch, 0)
                hold = delay * rnd.uniform(0.6, 1.3)
                if kc == last:                    # одну клавишу дважды — тем же пальцем
                    ev[-1] = (t - delay * 0.4, kc, False)
                last = kc
                if sh:
                    ev += [(t, SHIFT, True), (t + delay * 0.7, SHIFT, False)]
                    t += delay * 0.25
                ev += [(t, kc, True), (t + hold, kc, False)]
                t += delay * rnd.uniform(0.75, 1.25)
            t0, down = time.monotonic(), {}
            for at, kc, press in sorted(ev):
                time.sleep(max(0, t0 + at - time.monotonic()))
                fingers.key(kc, press)
                fingers.sync()

        words = WORDS * (2 + repeats // 3)
        for delay in (0.16, 0.10, 0.07, 0.045, 0.03):
            fails = 0
            for i in range(repeats):
                for typed, want in PHRASES:
                    if "@" in typed:
                        word = km.render(km.keys_for(words.pop(), 1), 0)
                        typed, want = typed.replace("@", word), want.replace("@", word)
                    target.request_group(0)
                    for kc in (37, 38):
                        fingers.key(kc, True)
                    for kc in (38, 37):
                        fingers.key(kc, False)
                    fingers.tap(22)
                    fingers.sync()
                    time.sleep(0.4)
                    type_text(typed, delay)
                    time.sleep(1.3)
                    got = read()
                    total += 1
                    if got != want:
                        fails += 1
                        print(f"  {int(delay * 1000)} мс: {got!r}")
            bad += fails
            print(f"{int(delay * 1000)} мс между нажатиями: сбоев {fails} из {repeats * len(PHRASES)}", flush=True)
        if "--keep" in sys.argv:
            shutil.copy(os.path.join(tmp, "daemon.log"), "/tmp/qwertsuken-live.log")
    finally:
        for p in reversed(procs):
            p.terminate()
            try:
                p.wait(3)
            except subprocess.TimeoutExpired:
                p.kill()
        shutil.rmtree(tmp, ignore_errors=True)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
