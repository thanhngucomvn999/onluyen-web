# -*- coding: utf-8 -*-
"""Dữ liệu câu hỏi cho web.

  content / text : văn bản thuần cho bộ giải (giữ nguyên cách làm sạch cũ)
  html           : HTML đã lọc whitelist để HIỂN THỊ (ảnh, chỉ số trên/dưới, bảng, công thức, tiếng Việt chuẩn NFC)
"""
import html as _html
import re
import time
import unicodedata
from html.parser import HTMLParser
from typing import Any, Dict, List, Optional

from images import ImageStore


# ----------------------------------------------------------------------------
# 1) Văn bản thuần (giữ nguyên hành vi cũ)
# ----------------------------------------------------------------------------
def _process_img_tag(match: re.Match) -> str:
    src = match.group(1).strip()
    return f" ![Hình ảnh]({src}) "


def clean_html(raw_html: str) -> str:
    if not raw_html:
        return ""
    raw_html = re.sub(r"<img[^>]+src=[\"']([^\"']+)[\"'][^>]*>", _process_img_tag, raw_html)
    raw_html = re.sub(r"<br\s*/?>", "\n", raw_html, flags=re.IGNORECASE)
    raw_html = re.sub(r"</p>", "\n", raw_html, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", " ", raw_html)
    text = re.sub(r"&nbsp;", " ", text)
    text = re.sub(r"&lt;", "<", text)
    text = re.sub(r"&gt;", ">", text)
    text = re.sub(r"&amp;", "&", text)
    text = re.sub(r"&quot;", '"', text)
    text = re.sub(r"&#39;|&apos;", "'", text)
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.split("\n")]
    lines = [line for line in lines if line]
    return "\n".join(lines)


# ----------------------------------------------------------------------------
# 2) HTML hiển thị: whitelist + công thức + ảnh
# ----------------------------------------------------------------------------
_TAGS = {
    "b", "strong", "i", "em", "u", "sub", "sup", "br", "p", "span", "div", "img",
    "table", "thead", "tbody", "tr", "td", "th", "ul", "ol", "li",
}
_VOID = {"br", "img"}
_DROP = {"script", "style", "iframe", "object", "embed", "svg", "link", "meta"}
_ATTRS = {"td": {"colspan", "rowspan"}, "th": {"colspan", "rowspan"}}
_HTTPS = re.compile(r"^https://", re.I)
_PLACEHOLDER = "<em>[Không hiển thị được ảnh]</em>"


def _nfc(s: str) -> str:
    return unicodedata.normalize("NFC", s)


class _Sanitizer(HTMLParser):
    def __init__(self, store: Optional[ImageStore]):
        super().__init__(convert_charrefs=True)
        self.store = store
        self.out: List[str] = []
        self.stack: List[str] = []
        self.skip = 0          # đang trong thẻ bị loại bỏ (script, style, ...)
        self.skip_nest = 0     # đang trong cây con KaTeX đã render sẵn (katex-html)
        self.in_math = 0
        self.math_display = False
        self.math_has_tex = False
        self.math_text: List[str] = []
        self.in_tex = False
        self.tex_buf: List[str] = []

    # ---- ảnh ----
    def _emit_img(self, attrs):
        a = dict(attrs)
        src = (a.get("src") or "").strip()
        alt = _html.escape(_nfc(a.get("alt") or "Hình ảnh"), quote=True)
        common = ' alt="%s" loading="lazy" decoding="async" referrerpolicy="no-referrer"' % alt
        if src.lower().startswith("data:image/"):
            if self.store is None:
                return
            iid = self.store.add(src)
            self.out.append('<img data-img="%s"%s>' % (iid, common) if iid else _PLACEHOLDER)
        elif _HTTPS.match(src):
            self.out.append('<img src="%s"%s>' % (_html.escape(src, quote=True), common))

    # ---- sự kiện parser ----
    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if self.skip_nest:
            if tag not in _VOID:
                self.skip_nest += 1
            return
        if tag == "span" and "katex-html" in (a.get("class") or ""):
            self.skip_nest = 1
            return
        if tag == "math":
            if self.in_math == 0:
                self.math_display = a.get("display") == "block"
                self.math_has_tex = False
                self.math_text = []
            self.in_math += 1
            return
        if self.in_math:
            if tag == "annotation" and "tex" in (a.get("encoding") or "").lower():
                self.in_tex = True
                self.tex_buf = []
            return
        if tag in _DROP:
            self.skip += 1
            return
        if self.skip or tag not in _TAGS:
            return
        if tag == "img":
            self._emit_img(attrs)
            return
        allowed = _ATTRS.get(tag, ())
        parts = ""
        for k, v in attrs:
            if k in allowed and v is not None:
                parts += ' %s="%s"' % (k, _html.escape(v, quote=True))
        self.out.append("<%s%s>" % (tag, parts))
        if tag not in _VOID:
            self.stack.append(tag)

    def handle_endtag(self, tag):
        if self.skip_nest:
            if tag not in _VOID:
                self.skip_nest -= 1
            return
        if self.in_math:
            if tag == "annotation" and self.in_tex:
                self.in_tex = False
                tex = "".join(self.tex_buf).strip()
                if tex:
                    self.math_has_tex = True
                    wrapped = "\\[%s\\]" % tex if self.math_display else "\\(%s\\)" % tex
                    self.out.append(_html.escape(wrapped, quote=False))
            elif tag == "math":
                self.in_math -= 1
                if self.in_math == 0 and not self.math_has_tex:
                    txt = " ".join("".join(self.math_text).split())
                    if txt:
                        self.out.append(_html.escape(_nfc(txt), quote=False))
            return
        if tag in _DROP:
            self.skip = max(0, self.skip - 1)
            return
        if self.skip or tag in _VOID or tag not in self.stack:
            return
        while self.stack:
            t = self.stack.pop()
            self.out.append("</%s>" % t)
            if t == tag:
                break

    def handle_data(self, data):
        if self.skip_nest or self.skip:
            return
        if self.in_math:
            (self.tex_buf if self.in_tex else self.math_text).append(data)
            return
        self.out.append(_html.escape(_nfc(data), quote=False))

    def finish(self) -> str:
        while self.stack:
            self.out.append("</%s>" % self.stack.pop())
        return "".join(self.out)


def sanitize_html(raw: str, store: Optional[ImageStore] = None) -> str:
    if not raw:
        return ""
    p = _Sanitizer(store)
    try:
        p.feed(raw)
        p.close()
    except Exception:
        return _html.escape(_nfc(clean_html(raw))).replace("\n", "<br>")
    return p.finish()


# ----------------------------------------------------------------------------
# 3) Parse đề
# ----------------------------------------------------------------------------
def parse_raw_questions(raw_list: List[Dict[str, Any]], store: Optional[ImageStore] = None) -> List[Dict[str, Any]]:
    questions = []
    for idx, item in enumerate(raw_list):
        std = item.get("dataStandard", {})
        if not std:
            std = item
        vi = std.get("languagesData", {}).get("vi", {})
        if not vi:
            lang_dict = std.get("languagesData", {})
            vi = lang_dict.get("en") or (list(lang_dict.values())[0] if lang_dict else {})

        step_id = std.get("stepId") or item.get("stepId") or idx
        ta = std.get("typeAnswer") or item.get("typeAnswer") or 0
        raw_content = vi.get("content", "")

        if ta == 1:
            q_type = "true_false"
        elif ta in (3, 5):
            q_type = "text"
        else:
            q_type = "choice"

        options = []
        for opt in (std.get("options", []) or vi.get("options", [])):
            raw_opt = opt.get("content", "")
            options.append({
                "idOption": opt.get("idOption", 0),
                "text": clean_html(raw_opt),
                "html": sanitize_html(raw_opt, store),
            })

        questions.append({
            "index": idx + 1,
            "stepId": step_id,
            "type": q_type,
            "typeAnswer": ta,
            "content": clean_html(raw_content),
            "html": sanitize_html(raw_content, store),
            "options": options,
        })
    return questions


def build_payload(test_data: Dict[str, Any]) -> Dict[str, Any]:
    store = ImageStore()
    questions = parse_raw_questions(test_data.get("data", []) or [], store)
    return {
        "questions": questions,
        "images": store.items,
        "put_url": test_data.get("preSignedUrlAnswer", ""),
        "start_time": test_data.get("startTime", int(time.time())),
    }
