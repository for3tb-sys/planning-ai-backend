"""Local knowledge retrieval, not a statutory decision engine."""
import hashlib
import json
import re
import unicodedata
from collections import Counter
from pathlib import Path

REQUIRED = ("معرف القاعدة","وصف الاشتراط","النص المنقول من المصدر","اسم الدليل","صفحة PDF","يفحص كإلزام")

def tokens(value):
    s = unicodedata.normalize("NFKC", str(value or "")).lower()
    s = re.sub(r"[\u064b-\u065f\u0670\u0640]", "", s)
    s = re.sub("[أإآ]", "ا", s)
    return re.findall(r"\w+", s)

class KnowledgeIndex:
    def __init__(self, rows):
        self._rows = {}
        self._terms = {}
        for row in rows:
            if any(row.get(k) is None or not str(row[k]).strip() for k in REQUIRED):
                raise ValueError("Incomplete provenance or rule fields")
            key = str(row[REQUIRED[0]]).strip()
            if key in self._rows:
                raise ValueError("Duplicate rule identifier: "+key)
            if row["يفحص كإلزام"] not in ("نعم","لا"):
                raise ValueError("Unknown obligation classification")
            self._rows[key] = dict(row)
            self._terms[key] = Counter(tokens(" ".join(str(row.get(k,"") or "") for k in (
                "وصف الاشتراط","النص المنقول من المصدر","التصنيف الرئيسي","التصنيف الفرعي","معرف القاعدة"))))
        if not self._rows:
            raise ValueError("Empty knowledge corpus")
        self.digest = hashlib.sha256(json.dumps(self._rows,sort_keys=True,ensure_ascii=False,default=str).encode()).hexdigest()

    @classmethod
    def from_xlsx(cls, path):
        from openpyxl import load_workbook
        book = load_workbook(Path(path),read_only=True,data_only=True)
        try:
            sheet = book["الاشتراطات"]
            header = None
            rows = []
            for cells in sheet.iter_rows(values_only=True):
                if header is None:
                    if "معرف القاعدة" in cells:
                        header = cells
                    continue
                row = {str(k):v for k,v in zip(header,cells) if k is not None}
                if row.get("معرف القاعدة"):
                    rows.append(row)
            if header is None:
                raise ValueError("Missing rule header")
            return cls(rows)
        finally:
            book.close()

    def get(self, key):
        return dict(self._rows[key])

    def summary(self):
        mandatory = sum(r["يفحص كإلزام"]=="نعم" for r in self._rows.values())
        return {"total":len(self._rows),"mandatory":mandatory,"reference":len(self._rows)-mandatory,"sha256":self.digest}

    def search(self, query, *, limit=10, route=None, mandatory_only=False):
        if not 1 <= limit <= 100:
            raise ValueError("Invalid result limit")
        q = set(tokens(query))
        ranked = []
        for key,row in self._rows.items():
            if mandatory_only and row["يفحص كإلزام"]!="نعم":
                continue
            if route is not None and row.get("المسار") not in ("ALL",route):
                continue
            score = sum(min(self._terms[key][t],3) for t in q)
            if score:
                ranked.append((score,key))
        ranked.sort(key=lambda item:(-item[0],item[1]))
        return [{"score":score,"rule":self.get(key),"applicability":"requires_verification"} for score,key in ranked[:limit]]
