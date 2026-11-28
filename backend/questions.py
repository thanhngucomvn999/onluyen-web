# -*- coding: utf-8 -*-
"""Xử lý dữ liệu câu hỏi: làm sạch HTML, parse đề, đóng gói payload cho web.

Module này KHÔNG biết gì về tài khoản / token. main.py chỉ gọi build_payload().
Hai dạng nội dung:
  - content / text : văn bản thuần (giữ nguyên cách làm sạch cũ, dùng cho bộ giải)
  - html           : HTML đã lọc theo whitelist, dùng để HIỂN THỊ (ảnh, chỉ số trên/dưới, bảng)
"""
import html as _html
import re
import time
from html.parser import HTMLParser
from typing import Any, Dict, List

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
# 2) HTML hiển thị: bộ lọc whitelist
# ----------------------------------------------------------------------------
_TAGS = {
    "b", "strong", "i", "em", "u", "sub", "sup", "br", "p", "span", "div", "img",
    "table", "thead", "tbody", "tr", "td", "th", "ul", "ol", "li",
}
_VOID = {"br", "img"}
_DROP = {"script", "style", "iframe", "object", "embed", "svg", "math", "link", "meta"}
_ATTRS = {
    "img": {"src", "alt"},
    "td": {"colspan", "rowspan"},
    "th": {"colspan", "rowspan"},
}
_DATA_IMG = re.compile(r"^data:image/(?:png|jpe?g|gif|webp);base64,[A-Za-z0-9+/=\s]+$", re.I)


class _Sanitizer(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out: List[str] = []
        self.stack: List[str] = []
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in _DROP:
            self.skip += 1
            return
        if self.skip or tag not in _TAGS:
            return
        allowed = _ATTRS.get(tag, ())
        parts = []
        for k, v in attrs:
            if k not in allowed or v is None:
                continue
            if tag == "img" and k == "src":
                v = v.strip()
                if not (_DATA_IMG.match(v) or v.lower().startswith("https://")):
                    return  # bỏ cả thẻ img nếu nguồn không an toàn
            parts.append(' %s="%s"' % (k, _html.escape(v, quote=True)))
        if tag == "img":
            parts.append(' loading="lazy" decoding="async" referrerpolicy="no-referrer"')
        self.out.append("<%s%s>" % (tag, "".join(parts)))
        if tag not in _VOID:
            self.stack.append(tag)

    def handle_endtag(self, tag):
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
        if not self.skip:
            self.out.append(_html.escape(data, quote=False))

    def finish(self) -> str:
        while self.stack:
            self.out.append("</%s>" % self.stack.pop())
        return "".join(self.out)


def sanitize_html(raw: str) -> str:
    if not raw:
        return ""
    p = _Sanitizer()
    try:
        p.feed(raw)
        p.close()
    except Exception:
        return _html.escape(clean_html(raw)).replace("\n", "<br>")
    return p.finish()


# ----------------------------------------------------------------------------
# 3) Parse đề
# ----------------------------------------------------------------------------
def parse_raw_questions(raw_list: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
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
        raw_opts = std.get("options", []) or vi.get("options", [])
        for opt in raw_opts:
            raw_opt = opt.get("content", "")
            options.append({
                "idOption": opt.get("idOption", 0),
                "text": clean_html(raw_opt),
                "html": sanitize_html(raw_opt),
            })

        questions.append({
            "index": idx + 1,
            "stepId": step_id,
            "type": q_type,
            "typeAnswer": ta,
            "content": clean_html(raw_content),
            "html": sanitize_html(raw_content),
            "options": options,
        })
    return questions


def build_payload(test_data: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "questions": parse_raw_questions(test_data.get("data", []) or []),
        "put_url": test_data.get("preSignedUrlAnswer", ""),
        "start_time": test_data.get("startTime", int(time.time())),
    }
