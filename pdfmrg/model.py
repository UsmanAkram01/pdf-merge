"""The project: which source items exist and the ordered list of output pages."""
import copy
import uuid
from dataclasses import dataclass, field, fields, asdict
from typing import Literal

FORMAT = 1
UNDO_DEPTH = 100
POSITIONS = ("bottom-center", "bottom-right", "top-right")


@dataclass
class Item:
    id: str
    kind: Literal["pdf", "image", "blank", "toc"]  # toc = contents page, drawn at export
    path: str | None
    page_count: int
    size: int = 0
    mtime: float = 0.0
    sha256: str = ""
    bookmark_title: str = ""
    bookmark_on: bool = True
    blank_size: tuple[float, float] | None = None

    @classmethod
    def new(cls, kind, path, page_count, **kw) -> "Item":
        return cls(id=uuid.uuid4().hex[:8], kind=kind, path=path, page_count=page_count, **kw)

    @classmethod
    def from_dict(cls, d: dict) -> "Item":
        names = {f.name for f in fields(cls)}
        d = {k: v for k, v in d.items() if k in names}
        if d.get("blank_size") is not None:
            d["blank_size"] = tuple(d["blank_size"])
        return cls(**d)


@dataclass
class PageRef:
    item_id: str
    index: int
    rotation: int = 0


@dataclass
class PageNumberSettings:
    enabled: bool = False
    position: str = "bottom-center"
    fmt: str = "Page {n} of {total}"
    skip_first: int = 1
    start: int = 1
    fontsize: int = 10

    @classmethod
    def from_dict(cls, d: dict) -> "PageNumberSettings":
        names = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in (d or {}).items() if k in names})


@dataclass
class Project:
    name: str = ""   # empty until the user names it
    items: dict[str, Item] = field(default_factory=dict)
    pages: list[PageRef] = field(default_factory=list)
    page_numbers: PageNumberSettings = field(default_factory=PageNumberSettings)

    def __post_init__(self):
        self._undo: list = []
        self._redo: list = []

    # -- undo support ---------------------------------------------------
    def _state(self):
        return copy.deepcopy((self.name, self.items, self.pages, self.page_numbers))

    def _restore(self, st):
        self.name, self.items, self.pages, self.page_numbers = copy.deepcopy(st)

    def _edit(self):
        self._undo.append(self._state())
        del self._undo[:-UNDO_DEPTH]
        self._redo.clear()

    def undo(self) -> bool:
        if not self._undo:
            return False
        self._redo.append(self._state())
        self._restore(self._undo.pop())
        return True

    def redo(self) -> bool:
        if not self._redo:
            return False
        self._undo.append(self._state())
        self._restore(self._redo.pop())
        return True

    # -- edits -----------------------------------------------------------
    def _check_positions(self, positions):
        ps = sorted(set(positions))
        if any(not isinstance(p, int) or p < 0 or p >= len(self.pages) for p in ps):
            raise ValueError("page position out of range")
        return ps

    def add_item(self, item: Item, at: int | None = None) -> None:
        self._edit()
        self.items[item.id] = item
        new = [PageRef(item.id, i) for i in range(item.page_count)]
        at = len(self.pages) if at is None else max(0, min(at, len(self.pages)))
        self.pages[at:at] = new

    def move_pages(self, positions: list[int], to: int) -> None:
        ps = self._check_positions(positions)
        if not ps:
            return
        self._edit()
        moving = [self.pages[p] for p in ps]
        to = max(0, min(to, len(self.pages)))
        to -= sum(1 for p in ps if p < to)
        rest = [r for i, r in enumerate(self.pages) if i not in set(ps)]
        rest[to:to] = moving
        self.pages = rest

    def move_item(self, item_id: str, to: int) -> None:
        self.move_pages([i for i, r in enumerate(self.pages) if r.item_id == item_id], to)

    def delete_pages(self, positions) -> None:
        ps = set(self._check_positions(positions))
        self._edit()
        self.pages = [r for i, r in enumerate(self.pages) if i not in ps]

    def rotate_pages(self, positions, delta: int) -> None:
        if delta % 90:
            raise ValueError("rotation must be a multiple of 90")
        ps = self._check_positions(positions)
        self._edit()
        for p in ps:
            self.pages[p].rotation = (self.pages[p].rotation + delta) % 360

    def remove_item(self, item_id: str) -> None:
        self._edit()
        self.items.pop(item_id, None)
        self.pages = [r for r in self.pages if r.item_id != item_id]

    def reload_item(self, item_id: str, fresh: Item) -> None:
        """Take a re-saved file with a different page count: all its new pages go where its first page was.
        Bookmark title/on stay; page-level rotations and deletions of the old version are dropped."""
        self._edit()
        it = self.items[item_id]
        it.path, it.page_count, it.size, it.mtime, it.sha256 = (fresh.path, fresh.page_count, fresh.size,
                                                                  fresh.mtime, fresh.sha256)
        positions = [i for i, r in enumerate(self.pages) if r.item_id == item_id]
        at = positions[0] if positions else len(self.pages)
        self.pages = [r for r in self.pages if r.item_id != item_id]
        self.pages[at:at] = [PageRef(item_id, i) for i in range(it.page_count)]

    def rename_bookmark(self, item_id: str, title: str) -> None:
        self._edit()
        self.items[item_id].bookmark_title = title

    def set_bookmark(self, item_id: str, on: bool) -> None:
        self._edit()
        self.items[item_id].bookmark_on = bool(on)

    def set_page_numbers(self, s: PageNumberSettings) -> None:
        self._edit()
        self.page_numbers = s

    # -- serialisation ---------------------------------------------------
    def to_dict(self) -> dict:
        return {
            "format": FORMAT,
            "name": self.name,
            "unnamed_default": "",   # since 0.1.1; before, every new project was called "Lab Manual"
            "items": [asdict(i) for i in self.items.values()],
            "pages": [asdict(r) for r in self.pages],
            "page_numbers": asdict(self.page_numbers),
        }

    @classmethod
    def from_dict(cls, d: dict) -> "Project":
        if not isinstance(d, dict) or d.get("format") != FORMAT:
            raise ValueError("not a PDF Merge project file")
        items = {}
        for raw in d.get("items", []):
            it = Item.from_dict(raw)
            items[it.id] = it
        pages = [PageRef(r["item_id"], int(r["index"]), int(r.get("rotation", 0)) % 360)
                 for r in d.get("pages", []) if r.get("item_id") in items]
        name = str(d.get("name", ""))
        if name == "Lab Manual" and "unnamed_default" not in d:
            name = ""   # the old default, not a name the user chose
        return cls(name=name, items=items, pages=pages,
                   page_numbers=PageNumberSettings.from_dict(d.get("page_numbers", {})))
