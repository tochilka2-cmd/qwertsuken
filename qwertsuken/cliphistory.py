"""История буфера обмена: чистая логика без GTK (покрыта тестами).

Можно сохранять на диск (файл доступен только владельцу) — см. save/load.
"""
import json
import os
import time
from dataclasses import dataclass, field

COPY = "copy"            # скопировано (Ctrl+C, меню «Копировать»)
SELECTION = "selection"  # просто выделено мышью или клавиатурой

MAX_TEXT = 100_000       # больше — не храним (это уже не фрагмент текста)
SELECTION_MERGE_WINDOW = 3.0  # секунды: выделение, которое продолжают тянуть, — одно


@dataclass
class Item:
    text: str
    kind: str
    at: float = field(default_factory=time.time)

    def preview(self, width=80):
        one = " ".join(self.text.split())
        return one if len(one) <= width else one[: width - 1] + "…"


class History:
    def __init__(self, size=50):
        self.size = size
        self.items = []   # новые сверху

    def add(self, text, kind=COPY, now=None):
        """Добавить запись. Возвращает True, если история изменилась."""
        if not text or not text.strip() or len(text) > MAX_TEXT:
            return False
        now = time.time() if now is None else now
        if kind == SELECTION and len(text.strip()) < 2:
            return False
        if self.items:
            top = self.items[0]
            # выделение растёт или сжимается, пока его тянут, — заменяем, а не плодим записи
            if (kind == SELECTION and top.kind == SELECTION and now - top.at < SELECTION_MERGE_WINDOW
                    and (text.startswith(top.text) or top.text.startswith(text)
                         or text.endswith(top.text) or top.text.endswith(text))):
                self.items[0] = Item(text, SELECTION, now)
                return True
        for i, it in enumerate(self.items):
            if it.text == text:
                # уже есть: поднимаем наверх; копирование «важнее» выделения
                self.items.pop(i)
                kind = COPY if COPY in (kind, it.kind) else kind
                break
        self.items.insert(0, Item(text, kind, now))
        del self.items[self.size:]
        return True

    def remove(self, index):
        if 0 <= index < len(self.items):
            self.items.pop(index)

    def clear(self):
        self.items.clear()

    def resize(self, size):
        self.size = max(5, int(size))
        del self.items[self.size:]

    # --- на диск -----------------------------------------------------------
    def save(self, path):
        """Записать историю в path (права 600, атомарно)."""
        os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
        data = {"version": 1, "items": [{"text": it.text, "kind": it.kind, "at": it.at}
                                        for it in self.items]}
        tmp = path + ".tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        os.replace(tmp, path)

    def load(self, path):
        """Прочитать историю из path. Битый или чужой файл — пустая история."""
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            items = []
            for d in data.get("items", []):
                text, kind = d.get("text"), d.get("kind")
                if isinstance(text, str) and text.strip() and len(text) <= MAX_TEXT \
                        and kind in (COPY, SELECTION):
                    items.append(Item(text, kind, float(d.get("at") or 0)))
            self.items = items[: self.size]
            return True
        except (OSError, ValueError, TypeError, AttributeError):
            return False

    def search(self, query):
        q = query.strip().lower()
        return [(i, it) for i, it in enumerate(self.items) if not q or q in it.text.lower()]
