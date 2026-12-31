"""Тесты детектора: python3 -m pytest tests/  (или python3 tests/test_detector.py).

Фразы прогоняются по словам с контекстом — так же, как это делает демон.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from qwertsuken.dicts import load_dictionaries
from qwertsuken.detector import Detector
if sys.platform == "win32":
    # Windows: раскладки грузим сами (на сборочной машине может быть только английская)
    from qwertsuken.win import api
    from qwertsuken.win.keymap import WinKeymap
    KM = WinKeymap([api.user32.LoadKeyboardLayoutW(k, 0) for k in ("00000409", "00000419", "00000422")])
else:
    from qwertsuken.keymap import Keymap
    KM = Keymap("us,ru,ua,us")
DICTS = load_dictionaries(["en", "ru", "uk"])
EN, RU, UA = 0, 1, 2


def run(sentence, meant, typed_in):
    """Человек хотел sentence в раскладке meant, а набирал в typed_in. Что получится."""
    d = Detector(KM, DICTS)
    group = typed_in
    out = []
    untouched = []  # [(keys, group)] слова подряд, которые не исправляли
    for w in sentence.split():
        keys = KM.keys_for(w, meant)
        r = d.decide(keys, group)
        if r:
            k = d.retro_count(untouched, r)
            for i in range(k):  # как демон: перепечатать и предыдущие слова
                pk, _ = untouched[len(untouched) - k + i]
                out[len(out) - k + i] = KM.render(pk, r.group)
            group = r.group  # демон переключает раскладку, дальше слова идут уже в ней
            d.note_word(r.lang)
            out.append(KM.render(keys, r.group))
            untouched = []
        else:
            d.note_word(d.classify(keys, group))
            out.append(KM.render(keys, group))
            untouched.append((keys, group))
    return " ".join(out)


def test_ru_typed_in_en():
    s = ("главная задача безошибочно переключать раскладку с русского на английский "
         "чтобы я об этом даже не думал")
    assert run(s, RU, EN) == s


def test_ru_short_start():
    s = "я не знаю как это сделать"
    assert run(s, RU, EN) == s


def test_en_typed_in_ru():
    s = "please send me the report today it is about the Linux keyboard layout switcher"
    assert run(s, EN, RU) == s


def test_correct_text_untouched():
    for s, g in [("git commit sudo apt install python ok yes the and for with on in at to it is",
                  EN),
                 ("привет мир как дела это не то в и я с к о у", RU),
                 ("qwerty asdf xyzzy nginx kubectl wget localhost teh recieve", EN)]:
        assert run(s, g, g) == s


def test_user_sentence_from_chat():
    """Первое сообщение пользователя, как оно было набрано (вместе с его опечатками)."""
    raw = ("kfdyfz pflfxf ,tpijdyj gthtrk.xfnm hfcrkflre c hecrjuj yf fyukbcrbq "
           "xnj,s z j, 'njv lf;t yt levfk")
    assert run(raw, EN, EN) == ("лавная задача безшовно переключать раскладку с руского на "
                                "англиский чтобы я об этом даже не думал")


def test_url_and_code_untouched():
    d = Detector(KM, DICTS)
    for w in ["google.com", "user@mail.ru", "x86_64", "v1.6.0", "ls -la"]:
        assert d.decide(KM.keys_for(w, EN), EN) is None, w


def test_exception_learned():
    d = Detector(KM, DICTS)
    keys = KM.keys_for("ghbdtn", EN)
    assert d.decide(keys, EN)
    d.exceptions.add("ghbdtn")
    assert d.decide(keys, EN) is None


def test_learned_word_forced():
    d = Detector(KM, DICTS)
    keys = KM.keys_for("qwer", EN)
    assert d.decide(keys, EN) is None
    d.learned["qwer"] = "ru"
    r = d.decide(keys, EN)
    assert r and r.word == "йцук"


def test_convert_selection_text():
    d = Detector(KM, DICTS)
    assert d.convert_text("Ghbdtn? rfr ltkf&")[2] == "Привет, как дела?"
    assert d.convert_text("Руддщ цщкдв 123!")[2] == "Hello world 123!"
    assert d.convert_text("ghbdtn\nvbh")[2] == "привет\nмир"
    assert d.convert_text("12345") is None
    assert d.convert_text("привет ☺") is None


def test_ukrainian_if_dictionary_installed():
    if "uk" not in DICTS:
        print("     (uk_UA словаря нет — пропуск; sudo apt install hunspell-uk)")
        return
    s = "привіт як справи сьогодні гарна погода"
    assert run(s, UA, EN) == s


def test_frequent_words_not_skipped():
    """Частое слово не уступает случайному сокращению из чужого словаря (мы = vs, за = pf)."""
    for w in "мы за же где ну бы их ещё без вид эту хлеб".split():
        r = Detector(KM, DICTS).decide(KM.keys_for(w, RU), EN)
        assert r and r.word == w, (w, r)
    for ctx in ((), ("en", "en"), ("ru", "ru")):
        for w in "the it. in if but here he, key. next be, by; 20th [x] `to`".split():
            d = Detector(KM, DICTS)
            for lang in ctx:
                d.note_word(lang)
            assert d.decide(KM.keys_for(w, EN), EN) is None, (w, ctx)


def test_undone_word_not_taken_along():
    d = Detector(KM, DICTS)
    prev, cur = KM.keys_for("cnjk", EN), KM.keys_for("lheu", EN)
    dec = d.decide(cur, EN)
    assert d.retro_count([(prev, EN)], dec) == 1
    d.exceptions.add("cnjk")
    assert d.retro_count([(prev, EN)], dec) == 0


def test_typo_fixed():
    d = Detector(KM, DICTS)
    for typed, lang, want in [("првиет", RU, "привет"), ("спсибо", RU, "спасибо"),
                              ("клавиатрура", RU, "клавиатура"), ("recieve", EN, "receive"),
                              ("keybaord", EN, "keyboard"), ("првиет,", RU, "привет,"),
                              ("привиет", RU, "привет")]:
        r = d.fix_typo(KM.keys_for(typed, lang), lang)
        assert r and r[1] == want, (typed, r and r[1])


def test_typo_prefers_frequent_word():
    """Вариантов исправления несколько — берётся самое частое слово (0.7.1).

    «привиет»: лишняя «и» → «привет», но «и» соседняя с «р» → «приврет» (тоже словарное).
    Остальные — та же развилка: лишняя буква против соседней клавиши (или двух
    соседних замен), и редкий вариант не должен выигрывать."""
    d = Detector(KM, DICTS)
    for typed, lang, want in [
            ("привиет", RU, "привет"),     # не «приврет»
            ("пирвет", RU, "привет"),      # перестановка; не «пирует»
            ("чтолбы", RU, "чтобы"),       # не «столбы» (ч→с)
            ("пгочему", RU, "почему"),     # не «прочему» (г→р)
            ("большне", RU, "больше"),     # не «большее» (н→е)
            ("можнет", RU, "может"),       # не «монет», не «пожнет»
            ("хорошео", RU, "хорошо"),     # не «хорошего», не «хорошел»
            ("wierd", EN, "weird"),        # не «wired»
            ("sporry", EN, "sorry"),       # не «sporty» (r→t)
            ("coupld", EN, "could"),       # не «couple» (d→e), не «coupled»
            ("woeld", EN, "world"),        # не «wield»
            ("couled", EN, "could")]:      # не «fouled», «coiled», «coupled»
        r = d.fix_typo(KM.keys_for(typed, lang), lang)
        assert r and r[1] == want, (typed, r and r[1])


def test_typo_similar_frequency_left_alone():
    """Варианты похожи по частоте — не угадываем, слово не трогаем."""
    d = Detector(KM, DICTS)
    for typed, lang in [("знаешт", RU),    # «знаешь» или «знает»
                        ("worls", EN)]:     # «world» или «works»
        assert d.fix_typo(KM.keys_for(typed, lang), lang) is None, typed


def test_pick_typo_by_frequency():
    """Выбор среди готовых вариантов: только частотные списки, без hunspell и раскладок."""
    d = Detector(KM, DICTS)
    if not all(DICTS[l].has_ranks for l in ("ru", "en")):
        print("     (частотных списков нет — пропуск)")
        return
    for lang, words, want in [
            ("ru", ["приврет", "привет"], "привет"),
            ("ru", ["привет", "приврет", "привит"], "привет"),
            ("ru", ["столбы", "чтобы"], "чтобы"),
            ("en", ["wired", "weird"], "weird"),
            ("en", ["sporty", "sorry"], "sorry"),
            ("ru", ["знает", "знаешь"], None),       # похожая частота
            ("en", ["works", "world"], None),
            ("ru", ["приврет", "привит"], None),     # ни одного частого слова
            ("en", ["utile"], None),                 # en: единственный, но редкий
            ("ru", ["приврет"], "приврет")]:         # ru: единственный вариант берём
        assert d._pick_typo(lang, words) == want, (words, d._pick_typo(lang, words))
        assert d._pick_typo(lang, list(reversed(words))) == want, ("порядок", words)


def test_typo_left_alone():
    d = Detector(KM, DICTS)
    for typed, lang in [("привет", RU), ("pleas", EN), ("helo", EN), ("Првиет", RU),
                        ("капец", RU), ("кринж", RU), ("async", EN), ("google.com", EN)]:
        assert d.fix_typo(KM.keys_for(typed, lang), lang) is None, typed
    d.exceptions.add("првиет")
    assert d.fix_typo(KM.keys_for("првиет", RU), RU) is None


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
