import datetime
import json
import threading
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
NOTES_FILE = BASE_DIR / "jarvis_notes.json"


class SessionMemory:
    """JARVIS Mark IX ইউনিভার্সাল ওয়ার্কিং মেমোরি (প্রোফাইল, ইউটিউব, ফাইল, UI ম্যাপ ও নোট)।"""

    def __init__(self):
        self._lock = threading.Lock()
        self.active_chrome_profile: str = ""
        self.last_list_type: str = ""  # "youtube" অথবা "files"

        self.last_youtube_query: str = ""
        self.last_youtube_results: list[dict] = []
        self.last_youtube_index: int = -1

        self.last_file_query: str = ""
        self.last_file_results: list[dict] = []

        self.last_ui_window: str = ""
        self.last_ui_elements: list[dict] = []

    def set_active_profile(self, profile_name: str):
        with self._lock:
            self.active_chrome_profile = profile_name.strip()

    def get_active_profile(self) -> str:
        with self._lock:
            return self.active_chrome_profile

    def get_last_list_type(self) -> str:
        with self._lock:
            return self.last_list_type

    # ---- YouTube মেমোরি ----
    def set_youtube_results(self, query: str, results: list[dict], played_index: int = -1):
        with self._lock:
            self.last_youtube_query = query
            self.last_youtube_results = list(results[:10])
            self.last_youtube_index = played_index
            if self.last_youtube_results:
                self.last_list_type = "youtube"

    def get_youtube_results(self) -> list[dict]:
        with self._lock:
            return list(self.last_youtube_results)

    def has_youtube_results(self) -> bool:
        with self._lock:
            return len(self.last_youtube_results) > 0

    def get_youtube_item(self, index: int) -> dict | None:
        with self._lock:
            if 0 <= index < len(self.last_youtube_results):
                self.last_youtube_index = index
                return dict(self.last_youtube_results[index])
            return None

    def get_next_youtube_item(self) -> tuple[int, dict | None]:
        with self._lock:
            if not self.last_youtube_results:
                return -1, None
            nxt = (self.last_youtube_index + 1) % len(self.last_youtube_results)
            self.last_youtube_index = nxt
            return nxt, dict(self.last_youtube_results[nxt])

    # ---- ফাইল মেমোরি ----
    def set_file_results(self, query: str, results: list[dict]):
        with self._lock:
            self.last_file_query = query
            self.last_file_results = list(results[:8])
            if self.last_file_results:
                self.last_list_type = "files"

    def has_file_results(self) -> bool:
        with self._lock:
            return len(self.last_file_results) > 0

    def get_file_item(self, index: int) -> dict | None:
        with self._lock:
            if 0 <= index < len(self.last_file_results):
                return dict(self.last_file_results[index])
            return None

    # ---- লাইভ UI ম্যাপ মেমোরি ----
    def set_ui_map(self, win_title: str, elements: list[dict]):
        with self._lock:
            self.last_ui_window = win_title
            self.last_ui_elements = list(elements)

    def get_ui_element(self, elem_id: int) -> dict | None:
        with self._lock:
            for el in self.last_ui_elements:
                if el.get("id") == int(elem_id):
                    return dict(el)
            return None

    # ---- AI Brain-এর জন্য ইউনিভার্সাল কনটেক্সট ----
    def build_context_block(self) -> str:
        with self._lock:
            lines = []
            if self.active_chrome_profile:
                lines.append(f"- বর্তমানে সক্রিয় Chrome প্রোফাইল: {self.active_chrome_profile}")
            if self.last_youtube_results:
                lines.append(f"- শেষ ইউটিউব সার্চ ('{self.last_youtube_query}')-এর টপ রেজাল্ট:")
                for i, item in enumerate(self.last_youtube_results[:5], start=1):
                    mark = " [চলছে]" if (i - 1) == self.last_youtube_index else ""
                    ch = f" ({item['channel']})" if item.get("channel") else ""
                    lines.append(f"  {i}. {item['title']}{ch} -> {item['url']}{mark}")
            if self.last_file_results:
                lines.append(f"- শেষ খোঁজা ফাইলসমূহ ('{self.last_file_query}'):")
                for i, f in enumerate(self.last_file_results[:5], start=1):
                    lines.append(f"  {i}. {f['name']} ({f['folder']})")
            return "\n".join(lines)

    # ---- নোট ----
    def save_note(self, note_text: str):
        notes = []
        if NOTES_FILE.exists():
            try:
                notes = json.loads(NOTES_FILE.read_text(encoding="utf-8"))
            except Exception:
                notes = []
        notes.append({
            "time": datetime.datetime.now().strftime("%d %b %I:%M %p"),
            "text": note_text.strip(),
        })
        NOTES_FILE.write_text(json.dumps(notes[-30:], ensure_ascii=False, indent=2), encoding="utf-8")

    def read_notes(self) -> str:
        if not NOTES_FILE.exists():
            return "এখনো কোনো নোট সেভ করা নেই।"
        try:
            notes = json.loads(NOTES_FILE.read_text(encoding="utf-8"))
        except Exception:
            return "নোট পড়তে সমস্যা হয়েছে।"
        if not notes:
            return "এখনো কোনো নোট সেভ করা নেই।"
        joined = "। ".join(n["text"] for n in reversed(notes[-3:]))
        return f"তোমার শেষ নোটগুলো হলো: {joined}।"


memory = SessionMemory()