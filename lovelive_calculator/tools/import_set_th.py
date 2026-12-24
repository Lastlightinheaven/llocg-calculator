"""Import a set: <SET>TH.xlsx Thai text -> CardTextTH.json, fill empty card_name_eng in <SET>.csv.

python tools/import_set_th.py <lovelive_calculator dir> <CSV stem> <xlsx name> [--write]
Same rules as the BP07/BP08 imports: emoji hearts -> <colorheart>, strip, one key per full card_no.
Rows whose base card_no is not in the sheet (reprints) are left to their existing text.
"""
import csv
import io
import json
import re
import sys
from pathlib import Path

root, stem, xlsx = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
WRITE = "--write" in sys.argv
sys.path.insert(0, str(root))
sys.stdout.reconfigure(encoding="utf-8")

import openpyxl  # noqa: E402
import card_db  # noqa: E402
from card_db import card_text_sort_key, normalize_card_no, strip_rarity_suffix  # noqa: E402

A = root / "Assets"
ws = openpyxl.load_workbook(A / xlsx, read_only=True).worksheets[0]
labels = {(r[0] or "").strip(): r[1:] for r in ws.iter_rows(values_only=True) if r[0]}
names, codes, texts = labels["ชื่อ"], labels["รหัส"], labels["ความสามารถ"]

EMOJI = [("❤️", "red"), ("❤", "red"), ("💚", "green"), ("💙", "blue"), ("💛", "yellow"),
         ("💜", "purple"), ("🩷", "pink"), ("🩶", "grey")]


def clean_text(t: str) -> str:
    t = t.strip()
    for e, c in EMOJI:
        t = t.replace(e, f"<{c}heart>")
    t = re.sub(r"(heart>)[ \t]+(?=<[a-z]+heart>)", r"\1", t)
    return "\n".join(line.rstrip() for line in t.split("\n"))


def eng_name(n: str) -> str:
    n = n.strip()
    m = re.search(r"\(\s*(.+?)\s*\)\s*$", n, re.S)
    if "\n" in n and m:
        return m.group(1).strip()
    return re.sub(r"\s+", " ", n)


sheet = {}
for n, c, t in zip(names, codes, texts):
    if not c:
        continue
    c = c.strip()
    entry = (eng_name(n or ""), clean_text(t) if t else "")
    if c in sheet and sheet[c] != entry:
        print("CONFLICT duplicate code", c, sheet[c][0], "vs", entry[0])
    sheet[c] = entry

# ---- CSV names ----
csv_path = A / "Card List" / f"{stem}.csv"
raw = csv_path.read_bytes()
crow = list(csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline="")))
I = {h: i for i, h in enumerate(crow[0])}

jp2en = {}
for row in card_db._iter_card_list_rows():
    jp, en = (row.get("card_name") or "").strip(), (row.get("card_name_eng") or "").strip()
    if jp and en and "＆" not in jp and "&" not in jp:
        jp2en.setdefault(re.sub(r"[ 　]", "", jp), en)


def lookup(jp: str) -> str:
    # Name mapping.json (curated) ก่อน แล้วค่อยใช้ค่าจาก CSV อื่น
    t = card_db._translate_name(jp)
    if t != jp:
        return t
    return jp2en.get(re.sub(r"[ 　]", "", jp), "")


_JP_CHARS = re.compile(r"[\u3040-\u30ff\u4e00-\u9fff]")


TYPO = {"Kosaka Honaka": "Kosaka Honoka"}
csv_changes = []
for r in crow[1:]:
    cn = normalize_card_no(r[I["card_no"]].strip())
    base = strip_rarity_suffix(cn)
    cur = r[I["card_name_eng"]]
    new = TYPO.get(cur, cur)
    if not cur.strip():
        jp = r[I["card_name"]]
        if base in sheet and sheet[base][0]:
            new = sheet[base][0]
        else:
            parts = re.split(r"[＆&]", jp)
            ens = [lookup(p) for p in parts]
            if all(ens):
                new = " & ".join(ens)
            elif not _JP_CHARS.search(jp):   # ไม่มีอักษรญี่ปุ่น = ชื่ออังกฤษอยู่แล้ว (μ's, ?←HEARTBEAT)
                new = jp.replace("！", "!").replace("？", "?").replace("　", " ")  # CYaRon！ → CYaRon!
        for bad, good in TYPO.items():
            new = new.replace(bad, good)
    if new != cur:
        csv_changes.append((r[I["card_no"]], r[I["card_name"]], cur, new))
        r[I["card_name_eng"]] = new

print(f"CSV card_name_eng changes: {len(csv_changes)}")
for c in csv_changes:
    print("  ", c)
print("still empty card_name_eng:",
      [(r[I["card_no"]], r[I["card_name"]]) for r in crow[1:] if not r[I["card_name_eng"]].strip()])

# ---- CardTextTH ----
text_path = A / "CardTextTH.json"
textdoc = json.loads(text_path.read_text(encoding="utf-8"))
cards = textdoc["cards"]
added, reprint, no_text = [], [], []
for r in crow[1:]:
    if r[I["card_type"]] == "エネルギー":
        continue
    cn = normalize_card_no(r[I["card_no"]].strip())
    base = strip_rarity_suffix(cn)
    if base not in sheet:
        reprint.append(cn)
        continue
    txt = sheet[base][1]
    if not txt:
        no_text.append((cn, bool(r[I["text_card"]].strip())))
        continue
    if cards.get(cn) and cards[cn] != txt:
        print("OVERWRITE", cn)
    cards[cn] = txt
    added.append(cn)

print(f"\nThai text added: {len(added)} keys ({len({strip_rarity_suffix(k) for k in added})} cards)")
print("not in sheet (reprints, keep existing text):", len(reprint))
print("no Thai text in sheet (cn, has JP text?):", no_text)
used = {strip_rarity_suffix(k) for k in added}
print("sheet codes with text not used:", [c for c in sheet if sheet[c][1] and c not in used])

if WRITE:
    out = io.StringIO(newline="")
    csv.writer(out, lineterminator="\r\n" if b"\r\n" in raw else "\n").writerows(crow)
    csv_path.write_bytes(b"\xef\xbb\xbf" + out.getvalue().encode("utf-8"))
    tag = f"{xlsx} ({stem} Thai text)"
    if tag not in textdoc.setdefault("sources", []):
        textdoc["sources"].append(tag)
    textdoc["cards"] = {k: cards[k] for k in sorted(cards, key=card_text_sort_key)}
    text_path.write_bytes((json.dumps(textdoc, ensure_ascii=False, indent=2) + "\n")
                         .replace("\n", "\r\n").encode("utf-8"))
    print("WRITTEN")
