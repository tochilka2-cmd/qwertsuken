"""Тесты истории буфера: python3 tests/test_cliphistory.py"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from qwertsuken.cliphistory import COPY, SELECTION, History


def test_newest_first_and_dedupe():
    h = History()
    h.add("один", COPY, now=1)
    h.add("два", COPY, now=2)
    h.add("один", COPY, now=3)
    assert [i.text for i in h.items] == ["один", "два"]


def test_size_limit():
    h = History(size=5)
    for n in range(10):
        h.add(f"t{n}", COPY, now=n)
    assert [i.text for i in h.items] == ["t9", "t8", "t7", "t6", "t5"]


def test_growing_selection_merged():
    h = History()
    h.add("при", SELECTION, now=10.0)
    h.add("привет", SELECTION, now=10.5)
    h.add("привет мир", SELECTION, now=11.0)
    assert [i.text for i in h.items] == ["привет мир"]
    h.add("мир", SELECTION, now=20.0)            # позже — это новое выделение
    assert [i.text for i in h.items] == ["мир", "привет мир"]


def test_copy_not_merged_and_wins_over_selection():
    h = History()
    h.add("привет", SELECTION, now=1)
    h.add("привет", COPY, now=2)
    assert len(h.items) == 1 and h.items[0].kind == COPY
    h.add("прив", SELECTION, now=2.5)            # после копирования не сливаем
    assert [i.text for i in h.items] == ["прив", "привет"]


def test_junk_ignored():
    h = History()
    assert not h.add("", COPY)
    assert not h.add("   \n", COPY)
    assert not h.add("x", SELECTION)             # одиночный символ выделения — шум
    assert h.add("x", COPY)                      # а скопированный — нет
    assert not h.add("a" * 200_000, COPY)


def test_search_and_remove():
    h = History()
    for t in ["Hello world", "привет", "hello again"]:
        h.add(t, COPY)
    assert [it.text for _, it in h.search("HELLO")] == ["hello again", "Hello world"]
    h.remove(0)
    assert [i.text for i in h.items] == ["привет", "Hello world"]


def test_preview():
    h = History()
    h.add("строка 1\n   строка 2\t" + "х" * 100, COPY)
    p = h.items[0].preview(30)
    assert len(p) == 30 and p.startswith("строка 1 строка 2") and p.endswith("…")


def test_save_and_load():
    import os
    import stat
    import tempfile
    h = History(size=3)
    for t in ["один", "два\nстроки", "три"]:
        h.add(t, COPY)
    h.add("выделено", SELECTION, now=1000.0)
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "sub", "clipboard.json")
        h.save(path)
        if os.name == "posix":   # в Windows права другие — файл лежит в профиле пользователя
            assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
        g = History(size=3)
        assert g.load(path)
        assert [(i.text, i.kind) for i in g.items] == [(i.text, i.kind) for i in h.items]
        small = History(size=5)
        small.size = 2
        small.load(path)
        assert len(small.items) == 2
        with open(path, "w") as f:
            f.write("{не json")
        bad = History()
        assert not bad.load(path) and bad.items == []
    assert not History().load("/нет/такого/файла.json")


if __name__ == "__main__":
    fails = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            try:
                fn()
                print("ok  ", name)
            except AssertionError as e:
                fails += 1
                print("FAIL", name, e)
    sys.exit(1 if fails else 0)
