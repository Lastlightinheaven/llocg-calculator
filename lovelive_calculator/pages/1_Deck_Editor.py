"""
Deck Editor — สร้าง/แก้ไข deck แล้ว sync กลับไปยัง Calculator หลัก.

Layout (2 columns):
  Left  (40%) : Filter panel + card browser (grid)
  Right (60%) : Deck list (ปรับจำนวน / ลบ) + summary bar + Apply button
"""
from __future__ import annotations

import base64
import sys
from pathlib import Path

import streamlit as st

# ---------------------------------------------------------------------------
# Path bootstrap — ต้องการเพื่อ import modules จาก lovelive_calculator/
# ---------------------------------------------------------------------------
_THIS_DIR = Path(__file__).parent          # pages/
_APP_DIR  = _THIS_DIR.parent              # lovelive_calculator/
if str(_APP_DIR) not in sys.path:
    sys.path.insert(0, str(_APP_DIR))

from models import Color, COLOR_EMOJI, COLOR_LABELS_TH, DeckComposition
from card_db import (
    DeckCard, get_card_index, get_live_cards, strip_rarity_suffix, display_names,
    load_love_points, LOVE_POINT_MAX, load_keyword_map, card_images_by_rarity,
    load_card_boxes,
)
import html as _html
import re as _re
import icons


def _bh_icon(tc) -> str:
    """icon blade heart ตาม trigger color (None = non-trigger) พร้อม fallback emoji."""
    s = icons.bladeheart(tc) if tc else icons.bladeheart_none()
    return s or (COLOR_EMOJI.get(tc, "⬛") if tc else "⬛")


def _special_blade(card_no: str) -> str:
    """Blade Heart พิเศษของการ์ด: 'orange' (b_heart08) / 'grey' (b_heart07) / ''.
    อ่านจาก LiveCard.special_heart (DeckCard ไม่มี field นี้) — cache map ต่อ list live_cards."""
    lcs = st.session_state.get("live_cards", [])
    cached = st.session_state.get("_special_blade_cache")
    if not cached or cached[0] is not lcs:
        m: dict = {}
        for lc in lcs:
            sh = lc.special_heart or ""
            kind = "orange" if "orangeblade" in sh else "grey" if "greyblade" in sh else ""
            if kind:
                m[lc.card_no] = kind
                m.setdefault(strip_rarity_suffix(lc.card_no), kind)
        cached = (lcs, m)
        st.session_state["_special_blade_cache"] = cached
    m = cached[1]
    return m.get(card_no) or m.get(strip_rarity_suffix(card_no), "")


def _card_bh_icon(card) -> str:
    """icon blade heart ของการ์ด — รวม Orange Blade (ไม่อยู่ใน trigger_color)."""
    if card is not None and _special_blade(card.card_no) == "orange":
        return icons.bladeheart_orange() or "🧡"
    return _bh_icon(card.trigger_color if card is not None else None)


_BLADE_ICON = icons.blade() or "⚔️"
_SCORE_ICON = icons.score() or "⭐"
_ENERGY_ICON = icons.energy() or "💎"

# keyword → {icon, hint} จาก Assets/keyword_map.json (โหลดครั้งเดียว)
_KEYWORD_MAP = load_keyword_map()
# จับ token ที่ครอบด้วย [ ] หรือ < > ทีละตัว
_TOKEN_RE = _re.compile(r"[<\[]([^<>\[\]]{1,24})[>\]]")

# token สัญลักษณ์ (heart/blade/E/score) → icon inline โดยตรง (ไม่มี tooltip, ไม่มีข้อความ)
# key เป็น lower-case; heart ใช้ icon ชุด heart_<สี> (grey → heart_none เพราะไม่มีไฟล์ heart_gray)
_HEART_SIZE = "1.15em"
_SYMBOL_ICON = {
    "e": lambda: icons.energy("1.15em"),
    "blade": lambda: icons.blade("1.15em"),
    "score": lambda: icons.score("1.15em"),
    "redheart": lambda: icons.icon_img("heart_red", _HEART_SIZE),
    "blueheart": lambda: icons.icon_img("heart_blue", _HEART_SIZE),
    "greenheart": lambda: icons.icon_img("heart_green", _HEART_SIZE),
    "yellowheart": lambda: icons.icon_img("heart_yellow", _HEART_SIZE),
    "purpleheart": lambda: icons.icon_img("heart_purple", _HEART_SIZE),
    "pinkheart": lambda: icons.icon_img("heart_pink", _HEART_SIZE),
    "greyheart": lambda: icons.icon_img("heart_none", _HEART_SIZE),
    "grayheart": lambda: icons.icon_img("heart_none", _HEART_SIZE),
    "allheart": lambda: icons.icon_img("heart_all", _HEART_SIZE),
    "heart_all": lambda: icons.icon_img("heart_all", _HEART_SIZE),
    # Blade Heart (trigger) — ข้อความแปลเขียนเป็น :triggerred: (แปลงเป็น <triggerred> ก่อน tokenize)
    **{f"trigger{_c}": (lambda _c=_c: icons.icon_img(f"bladeheart_{_c}", _HEART_SIZE))
       for _c in ("red", "blue", "green", "yellow", "purple", "pink", "all", "orange")},
}
# ":triggerorange:" → "<triggerorange>" ให้ _TOKEN_RE จับได้
_COLON_TRIGGER_RE = _re.compile(r":(trigger[a-z]+):", _re.I)


def render_card_text(text: str) -> str:
    """แปลง text_th เป็น HTML สำหรับ st.markdown(unsafe_allow_html):
      - [keyword] ที่รู้จัก → icon + ข้อความไทย + tooltip hint
      - token สัญลักษณ์ (<E>, <blade>, <pinkheart>, <score>) → icon inline
      - token อื่น (<Nijigasaki>, <Shibuya Kanon>) → คงข้อความ escape ไว้ในวงเล็บ
      - ข้อความปกติ → escape กัน HTML injection, \\n → <br>
    """
    if not text:
        return ""
    text = _COLON_TRIGGER_RE.sub(r"<\1>", text)

    def _repl(m: "_re.Match") -> str:
        raw = m.group(0)          # เช่น "[เมื่อเริ่ม Live]" หรือ "<blade>"
        key = m.group(1).strip()
        info = _KEYWORD_MAP.get(key)
        if info:
            icon_html = icons.icon_img(info["icon"], "1.25em") if info.get("icon") else ""
            hint = _html.escape(info.get("hint", ""), quote=True)
            label = _html.escape(key)
            inner = (f'{icon_html}<span style="font-weight:700;color:#ffd6f5;">'
                     f'[{label}]</span>')
            # ครอบด้วย span ที่มี tooltip (title) — hover เห็นความหมาย
            return (f'<span title="{hint}" style="cursor:help;'
                    f'border-bottom:1px dotted #b088c8;white-space:nowrap;">{inner}</span>')
        # token สัญลักษณ์ → icon inline (fallback เป็นข้อความ escape ถ้าไม่มีไฟล์ icon)
        sym = _SYMBOL_ICON.get(key.lower())
        if sym:
            return sym() or _html.escape(raw)
        # ไม่ใช่ token ที่รู้จัก (ชื่อ unit/member) → คงวงเล็บเดิม (escape)
        return _html.escape(raw)

    # escape ส่วนที่อยู่นอก token ก่อน แล้วค่อยแทน token
    # ทำโดย split ตาม token: ส่วน text ระหว่าง token ต้อง escape, ตัว token ให้ _repl จัดการ
    out, last = [], 0
    for m in _TOKEN_RE.finditer(text):
        out.append(_html.escape(text[last:m.start()]))
        out.append(_repl(m))
        last = m.end()
    out.append(_html.escape(text[last:]))
    return "".join(out).replace("\n", "<br>")
from deck_import import DeckEntry, compose_deck_from_entries
from deck_export import generate_deck_png

# ---------------------------------------------------------------------------
# Page config
# ---------------------------------------------------------------------------
st.set_page_config(
    page_title="Deck Editor — LLOCG",
    page_icon="✏️",
    layout="wide",
)

# ---------------------------------------------------------------------------
# Shared CSS (same dark theme tokens as main app)
# ---------------------------------------------------------------------------
st.markdown("""
<style>
@import url('https://fonts.googleapis.com/css2?family=Noto+Sans+Thai:wght@400;500;600;700;800&family=Noto+Sans:wght@400;500;600;700;800&display=swap');
:root {
    --llocg-pink:      #e91e8c;
    --llocg-pink-dark: #c4177a;
    --llocg-pink-light:#4a1535;
    --llocg-text:      #f0e6ff;
    --llocg-text-sub:  #c4a8d4;
    --llocg-card:      #2d1040;
    --llocg-border:    #6b2d6b;
    --llocg-shadow:    0 2px 12px rgba(233,30,140,0.2);
}
html, body { font-family: 'Noto Sans Thai', 'Noto Sans', sans-serif !important; }
h1 {
    font-weight: 800 !important; color: #fff !important;
    background: var(--llocg-pink) !important;
    padding: 0.55em 1.2em !important; border-radius: 0 0 16px 16px !important;
    margin-bottom: 1em !important; box-shadow: var(--llocg-shadow) !important;
}
h2 { font-weight: 700 !important; color: var(--llocg-pink) !important; border-bottom: 2px solid var(--llocg-border) !important; padding-bottom: 0.3em !important; }
h3 { font-weight: 700 !important; color: var(--llocg-pink) !important; }

div[data-testid="stButton"] > button {
    background: var(--llocg-pink) !important; color: #fff !important;
    border: none !important; border-radius: 8px !important;
    font-weight: 700 !important; padding: 0.45em 1.4em !important;
    box-shadow: 0 2px 8px rgba(233,30,140,0.4) !important;
}
div[data-testid="stButton"] > button:hover { background: var(--llocg-pink-dark) !important; }

div[data-testid="stTextInput"] input,
div[data-testid="stSelectbox"] div[data-baseweb="select"] {
    background: #1a0a2e !important; color: var(--llocg-text) !important;
    border-color: var(--llocg-border) !important;
}
[data-testid="stWidgetLabel"], [data-testid="stWidgetLabel"] p,
[data-testid="stWidgetLabel"] label, label[data-testid] {
    visibility: visible !important; width: auto !important;
    overflow: visible !important; height: auto !important; opacity: 1 !important;
}

/* Card tile in browser */
.card-tile {
    border: 2px solid var(--llocg-border);
    border-radius: 10px;
    overflow: hidden;
    cursor: pointer;
    transition: border-color 0.15s, box-shadow 0.15s;
    background: var(--llocg-card);
    margin-bottom: 4px;
}
.card-tile:hover { border-color: var(--llocg-pink); box-shadow: var(--llocg-shadow); }
.card-tile-label {
    font-size: 0.68rem; text-align: center;
    color: var(--llocg-text-sub); padding: 2px 4px 4px; line-height: 1.3;
}

/* Deck list row */
.deck-row {
    display: flex; align-items: center; gap: 6px;
    background: var(--llocg-card); border: 1px solid var(--llocg-border);
    border-radius: 8px; padding: 6px 10px; margin-bottom: 4px;
}
.deck-row-name { flex: 1; font-size: 0.82rem; color: var(--llocg-text); }
.deck-row-count {
    font-size: 1rem; font-weight: 700;
    color: var(--llocg-pink); min-width: 1.8em; text-align: center;
}

/* Card hover preview */
.card-preview-wrap {
    position: relative;
    display: inline-block;
    width: 100%;
}
.card-preview-popup {
    display: none;
    position: absolute;
    left: 80%;
    top: 50%;
    transform: translateY(-50%);
    margin-left: 10px;
    width: 208px;
    background: #1a0a2e;
    border: 2px solid var(--llocg-pink);
    border-radius: 12px;
    box-shadow: 0 6px 24px rgba(233,30,140,0.5);
    z-index: 9999;
    overflow: hidden;
    pointer-events: none;
}
.card-preview-popup img { width: 100%; display: block; }
.card-preview-wrap:hover .card-preview-popup { display: block; }



/* Summary bar */
.summary-bar {
    background: var(--llocg-card); border: 1.5px solid var(--llocg-border);
    border-radius: 10px; padding: 0.7rem 1rem; margin-bottom: 0.7rem;
    display: flex; gap: 1.5rem; align-items: center;
}
.summary-total { font-size: 1.4rem; font-weight: 800; color: var(--llocg-pink); }
.summary-warn  { color: #ffb347; font-weight: 700; font-size: 0.9rem; }
.summary-ok    { color: #7fff7f; font-weight: 700; font-size: 0.9rem; }

/* Trigger summary grid */
.trigger-grid {
    background: var(--llocg-card); border: 1.5px solid var(--llocg-border);
    border-radius: 10px; padding: 0.6rem 0.9rem; margin-bottom: 0.6rem;
}
.trigger-grid-title {
    font-size: 0.78rem; font-weight: 700; color: var(--llocg-text-sub);
    text-transform: uppercase; letter-spacing: 0.05em; margin-bottom: 0.45rem;
}
.trigger-chips { display: flex; flex-wrap: wrap; gap: 0.35rem; }
.tc { display: inline-flex; align-items: center; gap: 0.25rem;
      background: #1a0a2e; border: 1.5px solid var(--llocg-border);
      border-radius: 6px; padding: 2px 8px; font-size: 0.82rem; font-weight: 700; }
.tc-zero { opacity: 0.35; }
.tc-val { color: var(--llocg-pink); min-width: 1.4em; text-align: right; }

/* ปุ่มสลับ rarity ใน dialog — เล็ก minimal (override ปุ่มพิ้งค์ใหญ่ default)
   marker .rarity-switch ตามด้วย stHorizontalBlock ที่มีปุ่ม */
.rarity-switch + div [data-testid="stButton"] > button {
    padding: 1px 8px !important;
    font-size: 0.72rem !important;
    font-weight: 600 !important;
    min-height: 0 !important;
    border-radius: 6px !important;
    box-shadow: none !important;
    background: #1a0a2e !important;
    color: var(--llocg-text-sub) !important;
    border: 1px solid var(--llocg-border) !important;
}
.rarity-switch + div [data-testid="stButton"] > button:hover {
    border-color: var(--llocg-pink) !important;
    color: var(--llocg-text) !important;
    background: #1a0a2e !important;
}
/* rarity ที่เลือกอยู่ (primary) — เน้นด้วยขอบ/พื้นพิ้งค์จางๆ */
.rarity-switch + div [data-testid="stButton"] > button[kind="primary"] {
    background: rgba(233,30,140,0.18) !important;
    color: #ff6ec7 !important;
    border-color: var(--llocg-pink) !important;
}

</style>
""", unsafe_allow_html=True)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

@st.cache_resource(show_spinner=False)
def _card_img_src(image: str) -> str:
    """Cache base64-encoded images globally — encode once per process lifetime."""
    if not image:
        return ""
    if image.startswith("http://") or image.startswith("https://"):
        return image
    p = Path(image)
    if not p.is_absolute():
        p = _APP_DIR / p
    if not p.exists():
        return ""
    data = base64.b64encode(p.read_bytes()).decode()
    suffix = p.suffix.lower().lstrip(".")
    mime = "image/jpeg" if suffix in ("jpg", "jpeg") else f"image/{suffix}"
    return f"data:{mime};base64,{data}"


def _ensure_card_db_loaded() -> None:
    if "live_cards" not in st.session_state:
        cards, source = get_live_cards(force_refresh=False)
        st.session_state.live_cards = cards
        st.session_state.live_cards_source = source
    if "card_index" not in st.session_state:
        idx, source = get_card_index(force_refresh=False)
        st.session_state.card_index = idx
        st.session_state.card_index_source = source


def _apply_deck_composition(dc: DeckComposition) -> None:
    # เก็บใน _deck_comp (non-widget) — ไม่ถูก Streamlit reset เมื่อเปลี่ยนหน้า
    st.session_state["_deck_comp"] = {
        "red":       dc.trigger_counts.get(Color.RED, 0),
        "blue":      dc.trigger_counts.get(Color.BLUE, 0),
        "green":     dc.trigger_counts.get(Color.GREEN, 0),
        "yellow":    dc.trigger_counts.get(Color.YELLOW, 0),
        "purple":    dc.trigger_counts.get(Color.PURPLE, 0),
        "pink":      dc.trigger_counts.get(Color.PINK, 0),
        "all":       dc.all_trigger,
        "non_plain": dc.non_trigger - dc.score_plus_count,
        "sp":        dc.score_plus_count,
        "grey_blade": dc.grey_blade,
        "orange_blade": dc.orange_blade,
    }
    # ล้าง hand/WR keys เพื่อให้ app.py fingerprint ใหม่แล้วสร้าง widgets ใหม่
    for _k in list(st.session_state.keys()):
        if _k.startswith("wr_hand_n_") or _k.startswith("wr_extra_n_"):
            del st.session_state[_k]
    st.session_state.pop("wr_hand_n", None)
    st.session_state.pop("wr_extra_n", None)


def _lookup_card(card_no: str) -> DeckCard | None:
    """Lookup card by card_no with strip_rarity_suffix fallback."""
    idx: dict = st.session_state.get("card_index", {})
    return idx.get(card_no) or idx.get(strip_rarity_suffix(card_no))


@st.cache_resource(show_spinner=False)
def _love_points_map() -> dict:
    return load_love_points()


def _card_love_points(card_no: str) -> int:
    """Love Ka point ของการ์ด (match ด้วย base card_no) — 0 ถ้าไม่มี."""
    m = _love_points_map()
    return m.get(card_no) or m.get(strip_rarity_suffix(card_no), 0)


# ลำดับ rarity "หลัก" — การ์ดที่มีหลาย rarity จะโชว์ rarity ที่มาก่อนในลิสต์นี้ในกริด
# (ปกติ/แรกของการ์ด ก่อน variant พิเศษ). ที่ไม่อยู่ในลิสต์ = ท้ายสุด
_RARITY_PRIORITY = [
    "P", "N", "L", "SD", "SD2", "PE", "CL", "DUO", "PR", "PP", "RM",
    "R", "R+", "L+", "AR", "P+", "SEC", "SEC+", "PR+",
]
_RARITY_RANK = {r: i for i, r in enumerate(_RARITY_PRIORITY)}


def _rarity_suffix(card_no: str) -> str:
    base = strip_rarity_suffix(card_no)
    return card_no[len(base) + 1:] if card_no.startswith(base + "-") else ""


def _get_all_deck_cards() -> list[DeckCard]:
    """
    Return unique DeckCard list from card_index — 1 ใบต่อ base card_no.
    การ์ดที่มีหลาย rarity เลือก rarity หลัก (ตาม _RARITY_PRIORITY) มาเป็นตัวแทน.
    (ดู rarity อื่นได้ในหน้ารายละเอียดการ์ด — dialog มีปุ่มสลับ rarity).
    """
    idx: dict = st.session_state.get("card_index", {})
    best: dict[str, DeckCard] = {}          # base_card_no → card ที่เลือกไว้
    seen_full: set = set()
    for card in idx.values():
        if card.card_no in seen_full:
            continue
        seen_full.add(card.card_no)
        base = strip_rarity_suffix(card.card_no)
        cur = best.get(base)
        if cur is None:
            best[base] = card
            continue
        # เทียบ rank: ต่ำกว่า = หลักกว่า (ไม่อยู่ในลิสต์ = อันดับท้ายสุด)
        rank_new = _RARITY_RANK.get(_rarity_suffix(card.card_no), 999)
        rank_cur = _RARITY_RANK.get(_rarity_suffix(cur.card_no), 999)
        if rank_new < rank_cur:
            best[base] = card
    return list(best.values())


def _render_decklog_export(entries: list[dict], total_cards: int) -> None:
    """ส่วน Export ไป Decklog — POST จาก server ตรงไปยัง Decklog API (ไม่ต้องติดตั้งอะไร)."""
    from decklog_publish import publish_deck_to_decklog, DecklogPublishError

    st.markdown("### 📤 ส่งไป Decklog")

    default_title = st.session_state.get("imported_title", "") or "My Deck"
    deck_title = st.text_input(
        "ชื่อ Deck",
        value=st.session_state.get("_decklog_title_input", default_title),
        placeholder="ใส่ชื่อ Deck ที่จะแสดงบน Decklog",
        key="_decklog_title_input",
    )

    export_disabled = total_cards == 0
    if st.button(
        "📤 ส่งไป Decklog",
        use_container_width=True,
        disabled=export_disabled,
        help="สร้าง Deck ใหม่บน Decklog ทันที — ได้ลิงก์กลับมาพร้อมใช้",
        type="primary",
    ):
        title = deck_title.strip() or default_title
        with st.spinner("กำลังสร้าง Deck บน Decklog..."):
            try:
                result = publish_deck_to_decklog(entries, title=title)
                st.session_state["_decklog_result"] = result
            except DecklogPublishError as e:
                st.session_state["_decklog_result"] = str(e)

    result = st.session_state.get("_decklog_result")
    if result is not None:
        from decklog_publish import PublishResult
        if isinstance(result, PublishResult):
            st.success(f"✅ สร้าง Deck สำเร็จ! Deck Code: **{result.deck_id}**")
            st.markdown(
                f'<a href="{result.url}" target="_blank" '
                f'style="display:inline-block;background:#e91e8c;color:#fff;padding:10px 22px;'
                f'border-radius:8px;font-weight:700;text-decoration:none;font-size:0.95rem;'
                f'box-shadow:0 2px 8px rgba(233,30,140,0.4);">'
                f'🔗 เปิด Deck บน Decklog</a>',
                unsafe_allow_html=True,
            )
        else:
            st.error(f"เกิดข้อผิดพลาด: {result}")


# ---------------------------------------------------------------------------
# Session-state initialisation
# ---------------------------------------------------------------------------
_ensure_card_db_loaded()

# editor_entries: list[dict]  — {"card_no": str, "count": int}
if "editor_entries" not in st.session_state:
    # seed from imported_entries if available
    imported = st.session_state.get("imported_entries") or []
    st.session_state.editor_entries = [
        {"card_no": e.card_no, "count": e.count} for e in imported
    ]

# ---------------------------------------------------------------------------
# Page header
# ---------------------------------------------------------------------------
st.markdown("# ✏️ Deck Editor")
st.caption("สร้างหรือแก้ไข Deck — กด Apply เพื่อส่งกลับ Calculator หลัก")


# ---------------------------------------------------------------------------
# Card detail dialog (modal) — เปิดตอนกดแว่นขยาย 🔍
# ---------------------------------------------------------------------------
_HEART_TILE_ICON = {
    Color.RED: "heart_red", Color.BLUE: "heart_blue", Color.GREEN: "heart_green",
    Color.YELLOW: "heart_yellow", Color.PURPLE: "heart_purple", Color.PINK: "heart_pink",
    Color.GRAY: "heart_none", Color.ALL: "heart_all",
}


def _rarity_of(card_no: str) -> str:
    """ดึงส่วน rarity ท้าย card_no (เช่น PL!N-bp1-002-SEC → SEC)."""
    base = strip_rarity_suffix(card_no)
    return card_no[len(base) + 1:] if card_no.startswith(base + "-") else card_no


@st.dialog(" ", width="large")
def _show_card_dialog(card: DeckCard) -> None:
    """แสดงรายละเอียดการ์ดเป็น modal กลางจอ — รูปด้านบน (สลับ rarity ได้), stat tiles, ความสามารถ."""
    _text = render_card_text(card.text_th or "")
    _type_label = {"member": "🎭 Member", "live": "🎵 Live",
                   "energy": "🔋 Energy"}.get(card.card_type, card.card_type)
    _primary, _secondary = display_names(card.name, getattr(card, "name_alt", ""))
    _pts = _card_love_points(card.card_no)

    # รูปทุก rarity ของ base card เดียวกัน (P / P+ / R+ / SEC ...)
    _variants = card_images_by_rarity(card.card_no)  # [(full_card_no, image_url), ...]
    _sel_key = f"_dlg_rarity_{strip_rarity_suffix(card.card_no)}"
    # default = rarity ของการ์ดที่กด (ถ้าอยู่ในลิสต์) ไม่งั้นตัวแรก
    if _sel_key not in st.session_state:
        st.session_state[_sel_key] = next(
            (cn for cn, _ in _variants if cn == card.card_no),
            _variants[0][0] if _variants else card.card_no,
        )
    _cur_no = st.session_state[_sel_key]
    _cur_img = next((img for cn, img in _variants if cn == _cur_no), card.image)
    _src = _card_img_src(_cur_img) if _cur_img else ""

    _img_w = "230px" if card.card_type == "live" else "165px"
    _img_tag = (f'<img src="{_src}" style="width:{_img_w};max-width:70%;display:block;'
                f'margin:0 auto;border-radius:10px;box-shadow:0 4px 16px rgba(0,0,0,0.5);">'
                if _src else "")

    # meta row (type · card_no ตาม rarity ที่เลือก)
    _meta = f'{_type_label} &nbsp;·&nbsp; {_cur_no}'

    # stat tiles: cost / blade / hearts
    def _tile(inner: str, label: str) -> str:
        return (f'<div style="flex:1;background:#1a0a2e;border:1px solid #6b2d6b;'
                f'border-radius:10px;padding:8px 6px;text-align:center;">'
                f'<div style="font-size:1.1rem;font-weight:800;color:#f0e6ff;'
                f'display:flex;align-items:center;justify-content:center;gap:4px;'
                f'flex-wrap:wrap;">{inner}</div>'
                f'<div style="font-size:0.66rem;color:#b088c8;margin-top:2px;">{label}</div>'
                f'</div>')

    _tiles = []
    _tiles.append(_tile(f'{_ENERGY_ICON} {card.cost}' if card.cost else "—", "Energy"))
    if card.blade:
        _tiles.append(_tile(f'{_BLADE_ICON} {card.blade}', "เบลด"))
    if card.base_heart:
        _hearts = " ".join(
            f'{icons.icon_img(_HEART_TILE_ICON.get(_c, "heart_none"), "1.1em")}{_n}'
            for _c, _n in card.base_heart.items() if _n
        )
        if _hearts:
            _tiles.append(_tile(_hearts, "หัวใจ"))
    if _pts:
        _tiles.append(_tile(f'💠 {_pts}', "Deck Point"))

    st.markdown(
        f'<div style="text-align:center;">'
        f'{_img_tag}'
        f'</div>',
        unsafe_allow_html=True,
    )

    # ── ปุ่มสลับ rarity (แสดงเฉพาะเมื่อมีมากกว่า 1 แบบ) — เล็ก minimal, ชิดกลาง ──
    if len(_variants) > 1:
        st.markdown('<div class="rarity-switch"></div>', unsafe_allow_html=True)
        # ปุ่มอยู่คอลัมน์แคบตรงกลาง (spacer ซ้าย/ขวา) → ปุ่มไม่ยืดเต็มความกว้าง dialog
        _n = len(_variants)
        _cols = st.columns([3] + [1] * _n + [3])
        for _i, (_vno, _vimg) in enumerate(_variants):
            with _cols[_i + 1]:
                _active = _vno == _cur_no
                if st.button(_rarity_of(_vno), key=f"rar_{_sel_key}_{_i}",
                             use_container_width=True,
                             type="primary" if _active else "secondary"):
                    st.session_state[_sel_key] = _vno
                    st.rerun(scope="fragment")

    st.markdown(
        f'<div style="text-align:center;">'
        f'<div style="font-size:1.15rem;font-weight:800;color:#f0e6ff;margin-top:6px;">{_primary}</div>'
        + (f'<div style="font-size:0.82rem;color:#b088c8;">{_secondary}</div>' if _secondary else "")
        + f'<div style="font-size:0.74rem;color:#c4a8d4;margin-top:3px;">{_meta}</div>'
        f'</div>'
        f'<div style="display:flex;gap:8px;margin:14px 0 4px;">{"".join(_tiles)}</div>',
        unsafe_allow_html=True,
    )
    if _text:
        st.markdown(
            f'<div style="font-size:1.02rem;color:#f0e6ff;line-height:1.7;'
            f'background:#1a0a2e;border:1px solid #6b2d6b;border-radius:10px;'
            f'padding:12px 14px;margin-top:6px;">{_text}</div>',
            unsafe_allow_html=True,
        )


# ---------------------------------------------------------------------------
# Layout: Left = browser, Right = deck list
# ---------------------------------------------------------------------------
col_browser, col_deck = st.columns([4, 3], gap="large")

# ============================================================
# LEFT — Card Browser
# ============================================================
with col_browser:
    st.markdown("## 🔍 เลือกการ์ด")

    # ── Filter controls ──────────────────────────────────────
    all_cards = _get_all_deck_cards()
    _BH_COLORS = [Color.RED, Color.BLUE, Color.GREEN, Color.YELLOW, Color.PURPLE, Color.PINK]
    _all_costs = [c.cost for c in all_cards]
    cost_min_global = min(_all_costs) if _all_costs else 0
    cost_max_global = max(_all_costs) if _all_costs else 22
    _HF_OPTS = ["ทั้งหมด", "1", "2", "3", "4+", "ไม่มี"]
    # Blade: ตัวเลือกทีละค่า ถึงจำนวน Blade สูงสุดที่มีในเกมจริง (ขยายเองถ้ามีการ์ดใหม่)
    blade_max_global = max((c.blade for c in all_cards), default=0)
    _BLADE_OPTS = ["ทั้งหมด", "ไม่มี"] + [str(n) for n in range(1, blade_max_global + 1)]
    bh_options = ["ทั้งหมด"] + _BH_COLORS + [Color.ALL, "__orange__", "__non__"]
    # Box: 1 CSV = 1 Box — การ์ดพิมพ์ซ้ำ (เช่น SECL ใน BP08) ติดได้หลาย Box
    _box_by_base, _box_labels = load_card_boxes()
    _box_opts = ["ทั้งหมด"] + list(_box_labels)

    def _bh_label(x):
        if x == "ทั้งหมด":
            return "ทั้งหมด"
        if x == "__non__":
            return "⬛ Non"
        if x == "__orange__":
            return "🧡 Orange"
        if x == Color.ALL:
            return f"{COLOR_EMOJI[Color.ALL]} All"
        return COLOR_EMOJI[x]

    # ช่องค้นหาชื่อการ์ด — คงไว้เสมอ (นอกส่วนที่ซ่อน/แสดงได้)
    search = st.text_input("ค้นหาชื่อการ์ด", placeholder="ชื่อการ์ด / card no", key="editor_search")

    # ── ค้นจากความสามารถ (text_th) ──
    # คำค้นแนะนำ: label → คำจริงในการ์ด (บางคำมีหลายสำนวน ใช้ ' | ' คั่น = ตรงอย่างใดอย่างหนึ่ง)
    _ABILITY_CHIPS = {
        "เมื่อลง": "เมื่อเข้าสู่สนาม | เมื่อเข้าสู่ Stage",
        "เริ่ม Live": "เมื่อเริ่ม Live",
        "Live สำเร็จ": "เมื่อ Live สำเร็จ",
        "ใช้งาน": "ใช้งาน",
        "จั่ว": "จั่ว",
        "ทิ้งการ์ด": "ทิ้งการ์ด | ทิ้งมือ",
        "Wait": "Wait",
        "Baton": "Baton",
        "Position Change": "Position Change | ย้าย Area",
        "Formation Change": "Formation Change",
        "ได้ Blade": "ได้รับ <blade | ได้รับ (Blade",
        "Score+": "Score +",
        "Energy": "Energy",
        "ห้องพัก": "ห้องพัก",
    }
    # ปุ่มแนะนำเขียนค่าลง _editor_ability_pending → apply ก่อนสร้าง widget (Streamlit gotcha)
    if "_editor_ability_pending" in st.session_state:
        st.session_state["editor_ability"] = st.session_state.pop("_editor_ability_pending")
    ability = st.text_input(
        "ค้นจากความสามารถการ์ด", placeholder="เช่น จั่ว, Wait, Position Change, ได้รับ Blade",
        key="editor_ability",
        help="ค้นตรงตัวจากข้อความความสามารถ (ภาษาไทย) — คั่นหลายคำด้วยเว้นวรรค = ต้องมีครบทุกคำ",
    )

    # ── ปุ่มลัด keyword timing: icon คลิกได้ (กดค้นทันที / กดซ้ำ = ล้าง) ──
    # icon แสดงผ่าน markdown เหนือปุ่มว่าง (st.button ใส่ PNG ใน label ไม่ได้) — แพทเทิร์นเดียวกับ Blade Heart
    _KW_QUICK = [
        ("เมื่อเข้าสู่ Stage", "text_entry"),
        ("เมื่อเริ่ม Live", "text_live_start"),
        ("เมื่อ Live สำเร็จ", "text_live_success"),
        ("ต่อเนื่อง", "text_static"),
        ("ใช้งาน", "text_activate"),
        ("AUTO", "text_auto"),
    ]
    st.caption("🏷️ Keyword")
    _kw_cols = st.columns(len(_KW_QUICK))
    for _i, (_kw, _icon) in enumerate(_KW_QUICK):
        with _kw_cols[_i]:
            _active = (ability or "").strip() == _kw
            _icn = icons.icon_img(_icon, "1.7rem") or f"<span style='font-size:0.6rem'>{_kw}</span>"
            st.markdown(
                f"<div style='text-align:center;height:1.9rem;line-height:1.9rem;"
                f"opacity:{'1' if _active else '0.85'}'>{_icn}</div>",
                unsafe_allow_html=True)
            if st.button("", key=f"kwbtn_{_i}", use_container_width=True,
                         type="primary" if _active else "secondary", help=_kw):
                # กดปุ่มที่ active อยู่ = ล้างคำค้น, ไม่งั้น = ตั้งค่าเป็น keyword นั้น
                st.session_state["_editor_ability_pending"] = "" if _active else _kw
                st.rerun()

    # คำแนะนำแบบ autocomplete — โผล่เฉพาะตอนพิมพ์ และกรองตามสิ่งที่พิมพ์
    _ab_cur = (ability or "").strip().lower()
    if _ab_cur:
        # การพิมพ์แบบ AND: พิจารณาเฉพาะคำสุดท้ายที่กำลังพิมพ์
        _typed = _ab_cur.split()[-1] if _ab_cur.split() else ""
        _suggest = [(lbl, term) for lbl, term in _ABILITY_CHIPS.items()
                    if _typed and (_typed in lbl.lower() or _typed in term.lower())
                    and term.lower() != _ab_cur]
        if _suggest:
            st.caption("💡 แนะนำ:")
            _sug_cols = st.columns(min(len(_suggest), 6))
            for _i, (_lbl, _term) in enumerate(_suggest[:6]):
                with _sug_cols[_i]:
                    if st.button(_lbl, key=f"absug_{_i}", use_container_width=True,
                                 help=f"ค้น: {_term}"):
                        st.session_state["_editor_ability_pending"] = _term
                        st.rerun()

    # ปุ่มเปิด/ปิดส่วนตัวกรอง
    st.session_state.setdefault("_editor_filters_open", True)
    _flt_open = st.session_state["_editor_filters_open"]
    if st.button("🔽 ซ่อนตัวกรอง" if _flt_open else "🔼 แสดงตัวกรอง", key="editor_toggle_filters"):
        st.session_state["_editor_filters_open"] = not _flt_open
        st.rerun()

    _snap = st.session_state.get("_editor_flt_snap", {})

    if _flt_open:
        # seed/restore ค่า widget จาก snapshot (widget key อาจถูกลบตอนซ่อน)
        st.session_state.setdefault("editor_filter_type", _snap.get("type", "ทั้งหมด"))
        st.session_state.setdefault("editor_filter_box", _snap.get("box", "ทั้งหมด"))
        st.session_state.setdefault("editor_filter_group", _snap.get("group", "ทั้งหมด"))
        st.session_state.setdefault("editor_filter_unit", _snap.get("unit", "ทั้งหมด"))
        st.session_state.setdefault("editor_filter_bh_pills", _snap.get("bh", "ทั้งหมด"))
        for _c in _BH_COLORS:
            st.session_state.setdefault(f"editor_hf_{_c.value}",
                                        _snap.get("hearts", {}).get(_c.value, "ทั้งหมด"))
        st.session_state.setdefault("editor_filter_cost",
                                    tuple(_snap.get("cost") or (cost_min_global, cost_max_global)))

        with st.container():
            type_options = ["ทั้งหมด", "member", "live"]
            type_labels  = {"ทั้งหมด": "ทั้งหมด", "member": "🎭 Member", "live": "🎵 Live"}
            sel_type = st.selectbox("ประเภทการ์ด", options=type_options,
                                    format_func=lambda x: type_labels.get(x, x),
                                    key="editor_filter_type")

            if st.session_state.get("editor_filter_box") not in _box_opts:
                st.session_state["editor_filter_box"] = "ทั้งหมด"
            sel_box = st.selectbox("Box", options=_box_opts,
                                   format_func=lambda x: _box_labels.get(x, x),
                                   key="editor_filter_box",
                                   help="กรองตาม Box ที่การ์ดถูกพิมพ์ — การ์ดพิมพ์ซ้ำจะแสดงในทุก Box ที่มี")

            groups = sorted({c.series for c in all_cards if c.series})
            _g_opts = ["ทั้งหมด"] + groups
            if st.session_state.get("editor_filter_group") not in _g_opts:
                st.session_state["editor_filter_group"] = "ทั้งหมด"
            sel_group = st.selectbox("กลุ่ม (Series)", options=_g_opts, key="editor_filter_group")

            units = sorted({c.unit for c in all_cards if c.unit})
            _u_opts = ["ทั้งหมด"] + units
            if st.session_state.get("editor_filter_unit") not in _u_opts:
                st.session_state["editor_filter_unit"] = "ทั้งหมด"
            sel_unit = st.selectbox("ยูนิต", options=_u_opts, key="editor_filter_unit")

            st.markdown(f"{_BLADE_ICON} **Blade Heart**", unsafe_allow_html=True)
            # แถวปุ่มไอคอนคลิกได้ (st.pills แสดง PNG ไม่ได้ จึงใช้ปุ่ม + icon แทน) — เหลือแต่ไอคอน
            _bh_cur = st.session_state.get("editor_filter_bh_pills", "ทั้งหมด") or "ทั้งหมด"
            _bh_cols = st.columns(len(bh_options))
            for _i, _opt in enumerate(bh_options):
                with _bh_cols[_i]:
                    if _opt == "ทั้งหมด":
                        # ไม่มีไอคอนประจำ → แสดงข้อความเล็กบรรทัดเดียว (แทนไอคอน) ปุ่มว่าง
                        _icn = ("<span style='font-size:0.6rem;font-weight:700;"
                                "white-space:nowrap'>ทั้งหมด</span>")
                        _lbl = ""
                    elif _opt == "__non__":
                        _icn, _lbl = icons.bladeheart_none("1.6rem") or "⬛", ""
                    elif _opt == "__orange__":
                        _icn, _lbl = icons.bladeheart_orange("1.6rem") or "🧡", ""
                    else:
                        _icn, _lbl = icons.bladeheart(_opt, "1.6rem") or COLOR_EMOJI.get(_opt, ""), ""
                    if _icn:
                        st.markdown(
                            f"<div style='text-align:center;height:1.8rem;line-height:1.8rem'>{_icn}</div>",
                            unsafe_allow_html=True)
                    if st.button(_lbl, key=f"bhbtn_{_i}", use_container_width=True,
                                 type="primary" if _bh_cur == _opt else "secondary",
                                 help=("ทั้งหมด" if _opt == "ทั้งหมด"
                                       else "Non-Trigger" if _opt == "__non__"
                                       else "Orange Blade" if _opt == "__orange__"
                                       else "All Trigger" if _opt == Color.ALL
                                       else COLOR_LABELS_TH.get(_opt, ""))):
                        st.session_state["editor_filter_bh_pills"] = _opt
                        st.rerun()
            sel_bh = st.session_state.get("editor_filter_bh_pills", "ทั้งหมด") or "ทั้งหมด"

            st.markdown("**❤️ จำนวนหัวใจของการ์ด**")
            heart_filters = {}
            for _c in _BH_COLORS:
                _hc = st.columns([1, 9])
                with _hc[0]:
                    _hic = icons.bladeheart(_c, "1.5rem") or f"<span style='font-size:1.35rem'>{COLOR_EMOJI[_c]}</span>"
                    st.markdown(
                        f"<div style='padding-top:4px;text-align:center'>{_hic}</div>",
                        unsafe_allow_html=True)
                with _hc[1]:
                    heart_filters[_c] = st.pills(
                        f"heart_{_c.value}", options=_HF_OPTS, selection_mode="single",
                        key=f"editor_hf_{_c.value}", label_visibility="collapsed") or "ทั้งหมด"

            st.markdown(f"{_BLADE_ICON} **จำนวน Blade ของการ์ด**", unsafe_allow_html=True)
            blade_filter = st.pills(
                "blade_count", options=_BLADE_OPTS, selection_mode="single",
                key="editor_blade_filter", label_visibility="collapsed") or "ทั้งหมด"

            cost_range = st.slider("ค่าคอส", min_value=cost_min_global,
                                   max_value=cost_max_global, key="editor_filter_cost")

        # snapshot ให้ยังกรองได้ตอนซ่อน + restore ตอนเปิดกลับ
        st.session_state["_editor_flt_snap"] = {
            "type": sel_type, "box": sel_box, "group": sel_group, "unit": sel_unit, "bh": sel_bh,
            "hearts": {c.value: heart_filters[c] for c in _BH_COLORS},
            "blade": blade_filter,
            "cost": list(cost_range),
        }
    else:
        sel_type  = _snap.get("type", "ทั้งหมด")
        sel_box   = _snap.get("box", "ทั้งหมด")
        if sel_box not in _box_opts:
            sel_box = "ทั้งหมด"
        sel_group = _snap.get("group", "ทั้งหมด")
        sel_unit  = _snap.get("unit", "ทั้งหมด")
        sel_bh    = _snap.get("bh", "ทั้งหมด")
        heart_filters = {c: _snap.get("hearts", {}).get(c.value, "ทั้งหมด") for c in _BH_COLORS}
        blade_filter = _snap.get("blade", "ทั้งหมด")
        _cost = _snap.get("cost")
        cost_range = tuple(_cost) if _cost else (cost_min_global, cost_max_global)
        _n_active = (sum(1 for x in (sel_type, sel_box, sel_group, sel_unit, sel_bh)
                         if x != "ทั้งหมด")
                     + sum(1 for v in heart_filters.values() if v != "ทั้งหมด")
                     + (1 if blade_filter != "ทั้งหมด" else 0))
        st.caption(f"🔽 ตัวกรองถูกซ่อนอยู่ ({_n_active} เงื่อนไขกำลังใช้) — กด 'แสดงตัวกรอง' เพื่อแก้ไข")

    st.markdown("---")

    # ── Apply filters ─────────────────────────────────────────
    filtered: list[DeckCard] = []
    sq = search.strip().lower()

    # ค้นความสามารถ: แยกด้วย ' | ' เป็น OR-group ก่อน แล้วภายในแต่ละ group แยกช่องว่าง = AND
    #   "จั่ว Wait"              → ต้องมีทั้ง 'จั่ว' และ 'wait'
    #   "ทิ้งการ์ด | ทิ้งมือ"     → มีอย่างใดอย่างหนึ่งก็พอ (ชิปหลายสำนวน)
    aq = (ability or "").strip().lower()
    ability_groups: list[list[str]] = []      # OR ระหว่าง group, AND ภายใน group
    if aq:
        for _grp in aq.split("|"):
            _terms = _grp.split()
            if _terms:
                ability_groups.append(_terms)

    def _ability_match(txt: str) -> bool:
        if not ability_groups:
            return True
        low = txt.lower()
        return any(all(term in low for term in grp) for grp in ability_groups)

    for card in all_cards:
        if sel_type != "ทั้งหมด" and card.card_type != sel_type:
            continue
        if sel_box != "ทั้งหมด" and sel_box not in _box_by_base.get(
                strip_rarity_suffix(card.card_no), ()):
            continue
        if sel_group != "ทั้งหมด" and card.series != sel_group:
            continue
        if sel_unit != "ทั้งหมด" and card.unit != sel_unit:
            continue
        if sel_bh != "ทั้งหมด":
            if sel_bh == "__non__":
                # Grey/Orange Blade มี trigger_color=None แต่ให้หัวใจตอน Yell → ไม่ใช่ Non
                if card.trigger_color is not None or _special_blade(card.card_no):
                    continue
            elif sel_bh == "__orange__":
                if _special_blade(card.card_no) != "orange":
                    continue
            elif card.trigger_color != sel_bh:
                continue
        # กรองตามจำนวนหัวใจของการ์ด (base_heart) — ต้องผ่านทุกสีที่กำหนด (AND)
        _hf_skip = False
        for _c, _hsel in heart_filters.items():
            if _hsel == "ทั้งหมด":
                continue
            _n = card.base_heart.get(_c, 0)
            if _hsel == "4+":
                if _n < 4:
                    _hf_skip = True
                    break
            elif _hsel == "ไม่มี":
                if _n != 0:
                    _hf_skip = True
                    break
            elif _n != int(_hsel):
                _hf_skip = True
                break
        if _hf_skip:
            continue
        # กรองตามจำนวน Blade ของการ์ด (เลือกทีละค่าถึงจำนวนสูงสุดในเกม)
        if blade_filter != "ทั้งหมด":
            _want = 0 if blade_filter == "ไม่มี" else int(blade_filter)
            if card.blade != _want:
                continue
        if not (cost_range[0] <= card.cost <= cost_range[1]):
            continue
        if sq and sq not in card.name.lower() and sq not in card.card_no.lower():
            continue
        if ability_groups and not _ability_match(card.text_th or ""):
            continue
        filtered.append(card)

    # sort: type order then card_no
    _TYPE_ORDER = {"member": 0, "live": 1, "energy": 2}
    filtered.sort(key=lambda c: (_TYPE_ORDER.get(c.card_type, 9), c.card_no))

    # ── Pagination ────────────────────────────────────────────
    PAGE_SIZE = 30
    GRID_COLS = 5
    CARD_W    = 120

    total_filtered = len(filtered)
    total_pages    = max(1, (total_filtered + PAGE_SIZE - 1) // PAGE_SIZE)

    # reset page when filter changes
    _hf_sig = tuple((c.value, heart_filters[c]) for c in _BH_COLORS)
    filter_sig = (search, aq, sel_type, sel_box, sel_group, sel_unit, str(sel_bh), _hf_sig, blade_filter, cost_range)
    if st.session_state.get("_editor_filter_sig") != filter_sig:
        st.session_state["_editor_filter_sig"] = filter_sig
        st.session_state["_editor_page"] = 0

    cur_page = st.session_state.get("_editor_page", 0)
    cur_page = max(0, min(cur_page, total_pages - 1))

    page_start = cur_page * PAGE_SIZE
    page_cards = filtered[page_start : page_start + PAGE_SIZE]

    st.caption(f"แสดง {page_start+1}–{page_start+len(page_cards)} จาก {total_filtered:,} การ์ด (หน้า {cur_page+1}/{total_pages})")

    st.markdown("---")

    # ── Card grid (current page only) ─────────────────────────
    def _get_editor_counts() -> dict[str, int]:
        return {e["card_no"]: e["count"] for e in st.session_state.editor_entries}

    def _add_card(card_no: str) -> None:
        entries = st.session_state.editor_entries
        for e in entries:
            if e["card_no"] == card_no:
                e["count"] = min(e["count"] + 1, 50)
                return
        entries.append({"card_no": card_no, "count": 1})

    _GRID_COLS_LIVE   = 3
    _CARD_W_LIVE      = 220
    _GRID_COLS_MEMBER = GRID_COLS   # 5
    _CARD_W_MEMBER    = CARD_W      # 120

    ec = _get_editor_counts()

    # แยก live / non-live ก่อน แล้ว loop แต่ละกลุ่มอิสระ
    live_cards_page    = [c for c in page_cards if c.card_type == "live"]
    nonlive_cards_page = [c for c in page_cards if c.card_type != "live"]

    def _render_card(card: DeckCard, card_w: int) -> None:
        src = _card_img_src(card.image) if card.image else ""
        tc = card.trigger_color
        badge = _card_bh_icon(card)
        in_deck = ec.get(card.card_no, 0)
        border = "3px solid #e91e8c" if in_deck else "2px solid #6b2d6b"
        bg = "#2d1040"
        if src:
            _img_html = f'<img src="{src}" style="width:100%;display:block;">'
        else:
            _img_html = (
                f'<div style="height:80px;display:flex;align-items:center;'
                f'justify-content:center;color:#c4a8d4;font-size:0.65rem;'
                f'padding:4px;text-align:center;">{card.card_no}</div>'
            )
        _primary, _secondary = display_names(card.name, getattr(card, "name_alt", ""))
        _short_name = _primary[:18] + ("…" if len(_primary) > 18 else "")
        _alt_html = (f'<br><span style="color:#9b7bb5;font-size:0.58rem;">'
                     f'{_secondary[:20] + ("…" if len(_secondary) > 20 else "")}</span>') if _secondary else ""
        _count_html = f'<br><b style="color:#e91e8c">×{in_deck}</b>' if in_deck else ""
        _pts = _card_love_points(card.card_no)
        _pts_badge = (
            f'<div style="position:absolute;top:3px;left:3px;background:#ff2d8e;color:#fff;'
            f'font-weight:800;font-size:0.66rem;border-radius:50%;width:19px;height:19px;'
            f'display:flex;align-items:center;justify-content:center;z-index:2;'
            f'box-shadow:0 1px 3px rgba(0,0,0,0.55);" title="Deck Point">{_pts}</div>'
        ) if _pts else ""
        st.markdown(
            f'<div style="position:relative;border:{border};border-radius:10px;overflow:hidden;'
            f'background:{bg};margin-bottom:2px;max-width:{card_w}px;'
            f'margin-left:auto;margin-right:auto;">'
            f'{_pts_badge}'
            f'{_img_html}'
            f'<div style="font-size:0.62rem;text-align:center;color:#c4a8d4;'
            f'padding:2px 3px 4px;line-height:1.2;">'
            f'{badge} {_short_name}{_alt_html}{_count_html}'
            f'</div></div>',
            unsafe_allow_html=True,
        )
        c1, c2 = st.columns([1, 1])
        with c1:
            if st.button(
                "🔍",
                key=f"sel_{card.card_no}_{cur_page}",
                use_container_width=True,
                help="ดูรายละเอียด",
            ):
                _show_card_dialog(card)
        with c2:
            if st.button("＋", key=f"add_{card.card_no}_{cur_page}", use_container_width=True, help="เพิ่มเข้า Deck"):
                _add_card(card.card_no)
                st.rerun()

    for row_start in range(0, len(live_cards_page), _GRID_COLS_LIVE):
        row = live_cards_page[row_start : row_start + _GRID_COLS_LIVE]
        cols = st.columns(_GRID_COLS_LIVE)
        for j, card in enumerate(row):
            with cols[j]:
                _render_card(card, _CARD_W_LIVE)

    for row_start in range(0, len(nonlive_cards_page), _GRID_COLS_MEMBER):
        row = nonlive_cards_page[row_start : row_start + _GRID_COLS_MEMBER]
        cols = st.columns(_GRID_COLS_MEMBER)
        for j, card in enumerate(row):
            with cols[j]:
                _render_card(card, _CARD_W_MEMBER)

    # ── Pagination nav (ด้านล่าง grid) ───────────────────────
    pn_cols = st.columns([1, 1, 3, 1, 1])
    with pn_cols[0]:
        if st.button("⏮", disabled=(cur_page == 0), key="pg_first"):
            st.session_state["_editor_page"] = 0
            st.rerun()
    with pn_cols[1]:
        if st.button("◀", disabled=(cur_page == 0), key="pg_prev"):
            st.session_state["_editor_page"] = cur_page - 1
            st.rerun()
    with pn_cols[3]:
        if st.button("▶", disabled=(cur_page >= total_pages - 1), key="pg_next"):
            st.session_state["_editor_page"] = cur_page + 1
            st.rerun()
    with pn_cols[4]:
        if st.button("⏭", disabled=(cur_page >= total_pages - 1), key="pg_last"):
            st.session_state["_editor_page"] = total_pages - 1
            st.rerun()

# ============================================================
# RIGHT — Deck List
# ============================================================
with col_deck:
    st.markdown("## 📋 Deck ปัจจุบัน")

    entries: list[dict] = st.session_state.editor_entries
    idx: dict = st.session_state.get("card_index", {})

    # ── Summary bar ───────────────────────────────────────────
    total_cards  = sum(e["count"] for e in entries)
    total_member = sum(
        e["count"] for e in entries
        if (_lookup_card(e["card_no"]) or type("", (), {"card_type": ""})()).card_type == "member"
    )
    total_live = sum(
        e["count"] for e in entries
        if (_lookup_card(e["card_no"]) or type("", (), {"card_type": ""})()).card_type == "live"
    )

    def _rule_status(actual: int, expected: int, label: str) -> str:
        if actual == expected:
            return f'<span class="summary-ok">✅ {label} {actual}</span>'
        return f'<span class="summary-warn">⚠️ {label} {actual}/{expected}</span>'

    diff = total_cards - 60
    if diff == 0:
        total_status = '<span class="summary-ok">✅ 60 ใบ</span>'
    elif diff > 0:
        total_status = f'<span class="summary-warn">⚠️ เกิน ({diff:+d})</span>'
    else:
        total_status = f'<span class="summary-warn">⚠️ ขาด {-diff} ใบ</span>'

    # Love Ka Point — รวม points x จำนวนใบ ห้ามเกิน LOVE_POINT_MAX (9)
    total_love_points = sum(_card_love_points(e["card_no"]) * e["count"] for e in entries)
    if total_love_points > LOVE_POINT_MAX:
        love_status = (f'<span class="summary-warn">⚠️ 💠 Deck Point '
                       f'{total_love_points}/{LOVE_POINT_MAX} (เกิน {total_love_points - LOVE_POINT_MAX}!)</span>')
    else:
        love_status = f'<span class="summary-ok">💠 Deck Point {total_love_points}/{LOVE_POINT_MAX}</span>'

    st.markdown(
        f'<div class="summary-bar" style="flex-wrap:wrap;gap:0.8rem;">'
        f'<span class="summary-total">{total_cards} / 60</span>'
        f'{total_status}'
        f'&nbsp;|&nbsp;'
        f'{_rule_status(total_member, 48, "🎭 Member")}'
        f'&nbsp;·&nbsp;'
        f'{_rule_status(total_live, 12, "🎵 Live")}'
        f'&nbsp;|&nbsp;'
        f'{love_status}'
        f'</div>',
        unsafe_allow_html=True,
    )

    # ── Rule violations ───────────────────────────────────────
    rule_errors = []
    if total_cards != 60:
        rule_errors.append(f"Deck ต้องมีพอดี 60 ใบ (ปัจจุบัน {total_cards} ใบ)")
    if total_member != 48:
        rule_errors.append(f"Member ต้องมีพอดี 48 ใบ (ปัจจุบัน {total_member} ใบ)")
    if total_live != 12:
        rule_errors.append(f"Live ต้องมีพอดี 12 ใบ (ปัจจุบัน {total_live} ใบ)")
    if total_love_points > LOVE_POINT_MAX:
        rule_errors.append(
            f"💠 Deck Point รวม {total_love_points} แต้ม เกิน {LOVE_POINT_MAX} "
            f"(เกิน {total_love_points - LOVE_POINT_MAX} แต้ม) — ลดการ์ดที่มีแต้มลง"
        )

    # ── Trigger summary ───────────────────────────────────────
    _trig_counts: dict[Color | str, int] = {}
    _non_trig = 0
    _sp_count = 0
    _draw_count = 0
    _grey_blade_count = 0
    _orange_blade_count = 0
    live_lut = {c.card_no: c for c in st.session_state.get("live_cards", [])}
    for e in entries:
        card = _lookup_card(e["card_no"])
        if card is None:
            _non_trig += e["count"]
            continue
        lc = live_lut.get(card.card_no) or live_lut.get(strip_rarity_suffix(card.card_no))
        tc = card.trigger_color
        # b_heart07 (greyblade) — Yell เจอ ให้ wildcard ×2, นับแยกจาก non/trigger
        if lc and "greyblade" in (lc.special_heart or ""):
            _grey_blade_count += e["count"]
        # b_heart08 (orangeblade) — Yell เจอ ให้หัวใจส้ม ×1, นับแยกจาก non/trigger
        elif lc and "orangeblade" in (lc.special_heart or ""):
            _orange_blade_count += e["count"]
        elif tc in Color.trigger_colors():
            _trig_counts[tc] = _trig_counts.get(tc, 0) + e["count"]
        elif tc == Color.ALL:
            _trig_counts[Color.ALL] = _trig_counts.get(Color.ALL, 0) + e["count"]
        else:
            _non_trig += e["count"]
        if lc and lc.score_plus > 0:
            _sp_count += e["count"]
        # Draw trigger — assets เก็บ special_heart เป็น "blue:1, draw:1" ฯลฯ (draw มากับสี)
        if lc and "draw" in (lc.special_heart or ""):
            _draw_count += e["count"]

    _color_chips = [
        (Color.RED,    _bh_icon(Color.RED),    "แดง"),
        (Color.BLUE,   _bh_icon(Color.BLUE),   "น้ำเงิน"),
        (Color.GREEN,  _bh_icon(Color.GREEN),  "เขียว"),
        (Color.YELLOW, _bh_icon(Color.YELLOW), "เหลือง"),
        (Color.PURPLE, _bh_icon(Color.PURPLE), "ม่วง"),
        (Color.PINK,   _bh_icon(Color.PINK),   "ชมพู"),
    ]
    _all_val  = _trig_counts.get(Color.ALL, 0)
    _non_val  = _non_trig - _sp_count

    def _chip(emoji: str, label: str, val: int) -> str:
        zero_cls = " tc-zero" if val == 0 else ""
        return (f'<span class="tc{zero_cls}">'
                f'{emoji} {label} <span class="tc-val">{val}</span></span>')

    chips_html = "".join(
        _chip(emoji, label, _trig_counts.get(color, 0))
        for color, emoji, label in _color_chips
    )
    chips_html += _chip(_bh_icon(Color.ALL), "All", _all_val)
    chips_html += _chip(icons.bladeheart_none() or "⬛", "Non", _non_val)
    chips_html += _chip(_SCORE_ICON, "Score+", _sp_count)
    chips_html += _chip(icons.draw() or "🃏", "Draw", _draw_count)
    # b_heart07 — Blade Heart ที่ให้หัวใจเทา ×2 (แสดงเฉพาะเมื่อมีในเด็ค)
    if _grey_blade_count:
        chips_html += _chip("🩶🩶", "Grey Blade", _grey_blade_count)
    # b_heart08 — Orange Blade Heart ให้หัวใจส้ม ×1 (แสดงเฉพาะเมื่อมีในเด็ค)
    if _orange_blade_count:
        chips_html += _chip(icons.bladeheart_orange() or "🧡", "Orange", _orange_blade_count)

    st.markdown(
        f'<div class="trigger-grid">'
        f'<div class="trigger-grid-title">Trigger ใน Deck</div>'
        f'<div class="trigger-chips">{chips_html}</div>'
        f'</div>',
        unsafe_allow_html=True,
    )

    # ── Cost distribution chart ────────────────────────────────
    if entries:
        import altair as alt

        _COST_BINS = [
            ("1-3",  1,  3),
            ("4",    4,  4),
            ("5-8",  5,  8),
            ("9",    9,  9),
            ("10-11",10, 11),
            ("12-15",12, 15),
            ("16+",  16, 999),
        ]
        # สีไล่ระดับตาม Cost (ต่ำ→สูง: pink→purple→deep)
        _BIN_COLORS = ["#f472b6", "#e91e8c", "#c4177a", "#a0106a", "#7c3aed", "#5b21b6", "#3b0764"]

        bin_counts: dict[str, int] = {label: 0 for label, _, _ in _COST_BINS}
        for e in entries:
            card = _lookup_card(e["card_no"])
            c = card.cost if card else 0
            if c <= 0:
                continue
            for label, lo, hi in _COST_BINS:
                if lo <= c <= hi:
                    bin_counts[label] += e["count"]
                    break

        bin_order = [label for label, _, _ in _COST_BINS]
        chart_data = [
            {"Cost": label, "จำนวน": bin_counts[label], "สี": color}
            for (label, _, _), color in zip(_COST_BINS, _BIN_COLORS)
        ]

        max_val = max((d["จำนวน"] for d in chart_data), default=1)

        bars = (
            alt.Chart(alt.Data(values=chart_data))
            .mark_bar(cornerRadiusTopLeft=5, cornerRadiusTopRight=5)
            .encode(
                x=alt.X("Cost:N", sort=bin_order,
                        axis=alt.Axis(labelColor="#c4a8d4", labelFontSize=12,
                                      titleColor="#9d7bb0", titleFontSize=12,
                                      domainColor="#6b2d6b", tickColor="#6b2d6b")),
                y=alt.Y("จำนวน:Q",
                        scale=alt.Scale(domain=[0, max(max_val + 2, 6)]),
                        axis=alt.Axis(labelColor="#c4a8d4", labelFontSize=11,
                                      titleColor="#9d7bb0", titleFontSize=12,
                                      gridColor="#3a1a5a", domainColor="#6b2d6b",
                                      tickColor="#6b2d6b", tickMinStep=1)),
                color=alt.Color("สี:N", scale=None, legend=None),
                tooltip=[
                    alt.Tooltip("Cost:N", title="Cost Range"),
                    alt.Tooltip("จำนวน:Q", title="จำนวนการ์ด"),
                ],
            )
        )

        labels = (
            alt.Chart(alt.Data(values=chart_data))
            .mark_text(dy=-8, fontSize=12, fontWeight="bold", color="#f0e6ff")
            .encode(
                x=alt.X("Cost:N", sort=bin_order),
                y=alt.Y("จำนวน:Q"),
                text=alt.Text("จำนวน:Q"),
            )
        )

        chart = (
            (bars + labels)
            .properties(
                title=alt.TitleParams("Cost Distribution", color="#c4a8d4",
                                      fontSize=13, fontWeight="bold", anchor="start"),
                height=200,
                background="transparent",
                padding={"left": 8, "right": 8, "top": 8, "bottom": 4},
            )
            .configure_view(strokeWidth=0)
        )
        st.altair_chart(chart, use_container_width=True)

    # ── Import from Decklog button ─────────────────────────────
    if st.button("📥 โหลดจาก Deck ที่ Import แล้ว", use_container_width=True):
        imported = st.session_state.get("imported_entries") or []
        if imported:
            st.session_state.editor_entries = [
                {"card_no": e.card_no, "count": e.count} for e in imported
            ]
            st.rerun()
        else:
            st.warning("ยังไม่ได้ Import Deck จาก Decklog — ไปที่หน้าหลักก่อน")

    if st.button("🗑️ ล้าง Deck ทั้งหมด", use_container_width=True):
        st.session_state.editor_entries = []
        st.rerun()

    st.markdown("---")

    # ── Deck entry list ───────────────────────────────────────
    if not entries:
        st.info("Deck ว่างเปล่า — กด ＋ เพิ่ม การ์ดจากแถบซ้าย")
    else:
        # Group by type for display
        type_order_label = {"member": "🎭 Member", "live": "🎵 Live", "energy": "🔋 Energy", "": "❓ Unknown"}
        type_order_key   = {"member": 0, "live": 1, "energy": 2, "": 9}

        groups_display: dict[str, list[dict]] = {}
        for e in entries:
            card = _lookup_card(e["card_no"])
            t = card.card_type if card else ""
            groups_display.setdefault(t, []).append((card, e))

        for t in sorted(groups_display, key=lambda x: type_order_key.get(x, 9)):
            items = groups_display[t]
            # sort by cost ascending, unknown cost last
            items.sort(key=lambda x: (x[0].cost if x[0] else 999))
            group_total = sum(e["count"] for _, e in items)
            st.markdown(f"**{type_order_label.get(t, t)}** — {group_total} ใบ")

            for card, e in items:
                card_no = e["card_no"]
                count   = e["count"]
                name    = card.name if card else card_no
                tc      = card.trigger_color if card else None
                badge   = _card_bh_icon(card)
                cost    = card.cost if card else 0
                cost_str = f"Cost {cost}" if (card and cost > 0) else ""
                img_src = _card_img_src(card.image) if (card and card.image) else ""
                text_th = (card.text_th if card else "") or ""
                # build tooltip: รูป + text (ถ้ามี)
                text_th_escaped = text_th.replace("<", "《").replace(">", "》").replace('"', "&quot;").replace("\n", "<br>")
                text_html = (
                    f'<div style="font-size:0.72rem;color:#f0e6ff;padding:5px 7px 6px;'
                    f'line-height:1.5;border-top:1px solid #6b2d6b;">{text_th_escaped}</div>'
                    if text_th else ""
                )
                _img_tag = f'<img src="{img_src}" style="width:100%;display:block;">' if img_src else ""
                popup_html_full = (
                    f'<div class="card-preview-popup">{_img_tag}{text_html}</div>'
                ) if (img_src or text_th) else ""

                c1, c2, c3, c4, c5 = st.columns([4, 1, 1, 1, 1])
                with c1:
                    st.markdown(
                        f'<div class="card-preview-wrap">'
                        f'<div style="font-size:0.8rem;color:#f0e6ff;padding:6px 0;">'
                        f'{badge} {name}<br>'
                        f'<span style="font-size:0.68rem;color:#c4a8d4;">{card_no}</span>'
                        f'</div>'
                        f'{popup_html_full}'
                        f'</div>',
                        unsafe_allow_html=True,
                    )
                with c2:
                    st.markdown(
                        f'<div style="font-size:0.78rem;font-weight:700;color:#c4a8d4;'
                        f'text-align:center;padding-top:10px;">'
                        f'{_ENERGY_ICON + " " + str(cost) if cost_str else "—"}</div>',
                        unsafe_allow_html=True,
                    )
                with c3:
                    st.markdown(
                        f'<div style="font-size:1rem;font-weight:800;color:#e91e8c;'
                        f'text-align:center;padding-top:8px;">×{count}</div>',
                        unsafe_allow_html=True,
                    )
                with c4:
                    if st.button("－", key=f"dec_{card_no}"):
                        if count > 1:
                            e["count"] = count - 1
                        else:
                            st.session_state.editor_entries = [
                                x for x in st.session_state.editor_entries
                                if x["card_no"] != card_no
                            ]
                        st.rerun()
                with c5:
                    if st.button("＋", key=f"inc_{card_no}"):
                        e["count"] = min(count + 1, 50)
                        st.rerun()

    st.markdown("---")

    # ── Apply button ──────────────────────────────────────────
    if rule_errors:
        for err in rule_errors:
            st.warning(f"⚠️ {err}")

    apply_disabled = total_cards == 0 or bool(rule_errors)
    if st.button(
        "✅ Apply — ส่งกลับ Calculator",
        use_container_width=True,
        disabled=apply_disabled,
        type="primary",
    ):
        entries_objs = [
            DeckEntry(card_no=e["card_no"], count=e["count"])
            for e in st.session_state.editor_entries
        ]
        card_index = st.session_state.get("card_index", {})
        live_cards = st.session_state.get("live_cards", [])
        dc, warnings = compose_deck_from_entries(entries_objs, card_index, live_cards)
        _apply_deck_composition(dc)
        st.session_state.imported_entries = entries_objs
        st.session_state.imported_source  = "editor"
        st.session_state.imported_title   = "Deck Editor"
        if warnings:
            for w in warnings:
                st.warning(w)
        if rule_errors:
            st.warning("⚠️ Apply สำเร็จ แต่ Deck ยังไม่ถูกกฎ — ตรวจสอบจำนวนการ์ดอีกครั้ง")
        else:
            st.success(f"✅ Apply สำเร็จ! Deck {total_cards} ใบ (Member 48 / Live 12) — กลับหน้าหลักได้เลย")

    # ── Export PNG ────────────────────────────────────────────
    st.markdown("---")
    export_disabled = total_cards == 0
    if st.button(
        "🖼️ Export รูป Deck Sheet",
        use_container_width=True,
        disabled=export_disabled,
        help="สร้างรูป PNG สรุป Deck พร้อม Trigger และ Cost Distribution",
    ):
        with st.spinner("กำลังสร้างรูป..."):
            try:
                _card_index = st.session_state.get("card_index", {})
                _live_cards = st.session_state.get("live_cards", [])
                _title = st.session_state.get("imported_title", "") or "My Deck"
                png_bytes = generate_deck_png(
                    entries=st.session_state.editor_entries,
                    card_index=_card_index,
                    live_cards=_live_cards,
                    title=_title,
                    lookup_fn=_lookup_card,
                    strip_fn=strip_rarity_suffix,
                )
                st.session_state["_export_png"] = png_bytes
            except Exception as ex:
                st.error(f"เกิดข้อผิดพลาด: {ex}")

    if st.session_state.get("_export_png"):
        _png = st.session_state["_export_png"]
        st.download_button(
            label="⬇️ ดาวน์โหลด PNG",
            data=_png,
            file_name="deck_sheet.png",
            mime="image/png",
            use_container_width=True,
        )
        st.image(_png, caption="Preview", use_container_width=True)

    # ── Export to Decklog ─────────────────────────────────────
    st.markdown("---")
    _render_decklog_export(entries, total_cards)
