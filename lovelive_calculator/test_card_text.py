"""
ตรวจ Assets/CardTextTH.json — แหล่งเดียวของข้อความการ์ดภาษาไทย (รันหลังแก้ไฟล์ด้วยมือ)

รัน: python -m pytest test_card_text.py -q
"""
import json
import logging

from card_db import ASSETS_CARD_TEXT_TH, ASSETS_DIR, load_card_text_th, normalize_card_no


def test_file_is_valid_without_duplicate_keys():
    """JSON ถูกต้อง และไม่มี key ซ้ำ (json จะใช้ตัวหลังสุดเงียบๆ ทำให้แก้แล้วไม่เห็นผล)."""
    dups = []

    def no_dups(pairs):
        seen = set()
        for k, _ in pairs:
            if k in seen:
                dups.append(k)
            seen.add(k)
        return dict(pairs)

    data = json.loads(ASSETS_CARD_TEXT_TH.read_text(encoding="utf-8"), object_pairs_hook=no_dups)
    assert not dups, f"key ซ้ำ: {dups}"
    bad = [k for k, v in data["cards"].items() if not isinstance(v, str) or normalize_card_no(k) != k]
    assert not bad, f"key/ข้อความผิดรูปแบบ: {bad}"
    assert load_card_text_th()


def test_single_source_only():
    """CardTextFix.json ถูกรวมแล้ว — ถ้าโผล่กลับมา แอปจะไม่อ่าน ทำให้แก้ผิดไฟล์."""
    assert not (ASSETS_DIR / "CardTextFix.json").exists()


def test_broken_file_is_reported(tmp_path, caplog):
    """ไฟล์พังต้องไม่ทำแอปล่ม แต่ต้อง log บอกบรรทัดที่ผิด."""
    p = tmp_path / "CardTextTH.json"
    p.write_text('{"cards": {\n"A": "x"\n"B": "y"}}', encoding="utf-8")
    with caplog.at_level(logging.ERROR):
        assert load_card_text_th(p) == {}
    assert "line 3" in caplog.text
