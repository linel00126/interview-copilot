"""资料库：简历 / JD / 面经笔记的加载、解析，以及按问题检索注入。

目录结构（都在项目根下，可整个拷走）：

    profile/
      resume.pdf|resume.docx|resume.txt|resume.md   # 简历，任选一种
      jd.txt|jd.md|jd.pdf|jd.docx                   # 岗位要求
      notes/*.md|*.txt|*.docx|*.pdf                 # 面经 / 参考答案，可多份
      style.txt                                     # 可选：自定义回答风格
      .cache/                                       # 解析结果的文本缓存

文本提取优先级：pdf 用 PyMuPDF(fitz)，退 pypdf；docx 用 python-docx。都没装就报错提示。
"""
from __future__ import annotations

import hashlib
import math
import re
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROFILE_DIR = ROOT / "profile"
SUPPORTED = (".txt", ".md", ".markdown", ".pdf", ".docx")

# 中文虚词/高频字：参与切词只会造噪声（"么样""怎的"），检索时直接丢掉
STOPCHARS = set(
    "的地得了着过和与及或是在有就不都也很还那么这我你他她它们什怎吗呢吧啊呀哦么样为以对下上中个之其"
    "请问能说要会可以一些如何什么哪个哪些多少是否以及如果但是所以因为然后还有"
)
_CJK = re.compile(r"[\u4e00-\u9fff]+")
_LATIN = re.compile(r"[a-zA-Z][a-zA-Z0-9+#._/\-]{1,}")
_WS = re.compile(r"[ \t\u3000]+")


# ---------------------------------------------------------------- 文本提取
def _read_text_file(path: Path) -> str:
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "utf-8", "gbk", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _extract_pdf(path: Path) -> str:
    try:  # PyMuPDF 文本质量最好（新版本包名 pymupdf，老版本才叫 fitz）
        try:
            import pymupdf as fitz  # type: ignore
        except ImportError:
            import fitz  # type: ignore

        out = []
        with fitz.open(str(path)) as doc:
            for page in doc:
                out.append(page.get_text("text"))
        return "\n".join(out)
    except ImportError:
        pass
    try:
        from pypdf import PdfReader  # type: ignore

        reader = PdfReader(str(path))
        return "\n".join((p.extract_text() or "") for p in reader.pages)
    except ImportError as e:
        raise RuntimeError(
            "读 PDF 需要装解析库：python -m pip install pymupdf\n"
            "（或者把简历另存成 .txt / .docx 放进 profile 目录）"
        ) from e


def _extract_docx(path: Path) -> str:
    try:
        import docx  # type: ignore
    except ImportError as e:
        raise RuntimeError(
            "读 DOCX 需要装 python-docx：python -m pip install python-docx"
        ) from e
    d = docx.Document(str(path))
    parts = [p.text for p in d.paragraphs if p.text and p.text.strip()]
    for table in d.tables:
        for row in table.rows:
            cells = [c.text.strip() for c in row.cells if c.text and c.text.strip()]
            if cells:
                parts.append(" | ".join(cells))
    return "\n".join(parts)


def extract_text(path: Path) -> str:
    """把任意支持的文档变成纯文本（带 mtime+size 缓存）。"""
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(path)
    suffix = path.suffix.lower()
    if suffix in (".txt", ".md", ".markdown"):
        return _read_text_file(path).strip()

    cache_dir = path.parent / ".cache"
    try:
        cache_dir.mkdir(exist_ok=True)
        st = path.stat()
        key = hashlib.sha1(f"{path.name}:{st.st_mtime_ns}:{st.st_size}".encode()).hexdigest()[:16]
        cache_file = cache_dir / f"{path.stem}.{key}.txt"
        if cache_file.exists():
            return cache_file.read_text(encoding="utf-8").strip()
    except OSError:
        cache_file = None  # type: ignore[assignment]

    if suffix == ".pdf":
        text = _extract_pdf(path)
    elif suffix == ".docx":
        text = _extract_docx(path)
    else:
        raise RuntimeError(f"不支持的格式 {suffix}，请用 txt/md/pdf/docx")

    text = text.strip()
    if cache_file is not None:
        try:
            cache_file.write_text(text, encoding="utf-8")
        except OSError:
            pass
    return text


def find_profile_file(directory: Path, stem: str) -> Path | None:
    """在目录里找 resume.pdf / resume.docx / resume.txt 这类文件。"""
    if not directory.exists():
        return None
    for ext in (".txt", ".md", ".pdf", ".docx"):
        p = directory / f"{stem}{ext}"
        if p.exists():
            return p
    return None


# ---------------------------------------------------------------- 分词与检索
def tokenize(text: str) -> list[str]:
    """零依赖中英切词：英文按词，中文按「双字 + 去虚词」。

    不用 2-gram 直接切是因为会跨词边界造出「么样」这种假特征；
    这里要求双字里不含虚词字，实测噪声明显下降，也不需要 jieba 的 19MB 词典。
    """
    s = _WS.sub(" ", (text or "").strip())
    if not s:
        return []
    toks: list[str] = []
    for m in _LATIN.finditer(s):
        toks.append(m.group(0).lower().rstrip("._-/"))
    for run in _CJK.findall(s):
        if len(run) == 1:
            continue
        for i in range(len(run) - 1):
            a, b = run[i], run[i + 1]
            if a in STOPCHARS or b in STOPCHARS:
                continue
            toks.append(a + b)
    return toks


@dataclass
class NoteDoc:
    title: str
    path: Path
    mtime_ns: int = 0
    size: int = 0


@dataclass
class Entry:
    doc: str
    q: str
    a: str
    toks: list[str] = field(default_factory=list)

    @property
    def body(self) -> str:
        return "\n".join(x for x in (self.q, self.a) if x).strip()


_Q_RE = re.compile(r"^\s*(?:(?:问题|问)\s*\d*|Q\s*\d+)\s*[.、:：]?\s*(.*)$", re.I)
_A_RE = re.compile(r"^\s*(?:答案|答)\s*\d*\s*[：:]\s*(.*)$")
_HDR_RE = re.compile(r"^\s{0,3}(#{1,4})\s+(.+?)\s*$")

# 口语问法 ↔ 面经书面术语（检索时对查询做低权重扩展）
_SYNONYM_GROUPS: tuple[tuple[str, ...], ...] = (
    ("幻觉", "胡说", "瞎编", "编造", "不准确"),
    ("延迟", "卡顿", "首字", "太慢", "响应慢", "ttft"),
    ("微调", "精调", "lora", "sft", "qlora"),
    ("检索", "rag", "召回", "向量库", "重排", "rerank"),
    ("兜底", "降级", "容错", "熔断", "限流", "高可用"),
    ("显存", "oom", "爆显存", "内存溢出", "kvcache"),
    ("量化", "int8", "int4", "fp8", "awq", "gptq"),
    ("蒸馏", "小模型", "知识蒸馏"),
    ("并发", "qps", "吞吐", "高并发"),
    ("上下文", "记忆", "多轮", "context"),
)


def _build_syn_map() -> dict[str, set[str]]:
    mp: dict[str, set[str]] = {}
    for grp in _SYNONYM_GROUPS:
        tok_sets = [set(tokenize(w)) for w in grp]
        all_toks = set().union(*tok_sets)
        for ts in tok_sets:
            for t in ts:
                mp.setdefault(t, set()).update(all_toks - {t})
    return mp


_SYN_MAP = _build_syn_map()


def parse_entries(text: str) -> list[Entry]:
    """从面经正文切问答。兼容「问题1：/答案1：」「问：/答：」、Markdown 标题与纯文。"""
    entries: list[Entry] = []
    plain: list[str] = []
    cur: dict | None = None
    headings: dict[int, str] = {}

    def heading_label() -> str:
        return " / ".join(headings[lvl] for lvl in sorted(headings) if headings[lvl])

    def flush_plain(hdr: str) -> None:
        if not plain:
            return
        buf: list[str] = []
        size = 0
        overlap = ""
        for ln in plain:
            s = ln.strip()
            if buf and (size + len(ln) + 1 > 400 or (not s and size >= 240)):
                chunk = "\n".join(buf).strip()
                if chunk:
                    body = f"{overlap}\n{chunk}" if overlap and overlap not in chunk else chunk
                    entries.append(Entry(doc="", q=hdr, a=body))
                    overlap = chunk[-60:].lstrip() if len(chunk) > 80 else ""
                buf, size = [], 0
            if s or buf:
                buf.append(ln)
                size += len(ln) + 1
        chunk = "\n".join(buf).strip()
        if chunk:
            body = f"{overlap}\n{chunk}" if overlap and overlap not in chunk else chunk
            entries.append(Entry(doc="", q=hdr, a=body))
        plain.clear()

    def push() -> None:
        nonlocal cur
        if cur and (cur["q"] or cur["a"]):
            entries.append(Entry(doc="", q=cur["q"], a=cur["a"]))
        cur = None

    cur_hdr = ""
    for line in text.splitlines():
        mq, ma = _Q_RE.match(line), _A_RE.match(line)
        if mq:
            flush_plain(cur_hdr)
            push()
            cur = {"q": mq.group(1).strip(), "a": ""}
            continue
        if ma:
            flush_plain(cur_hdr)
            if cur is None:
                cur = {"q": cur_hdr, "a": ma.group(1).strip()}
            else:
                cur["a"] = (cur["a"] + "\n" if cur["a"] else "") + ma.group(1).strip()
            continue
        mh = _HDR_RE.match(line) if cur is None else None
        if mh:
            flush_plain(cur_hdr)
            lvl = len(mh.group(1))
            for k in [k for k in headings if k >= lvl]:
                del headings[k]
            headings[lvl] = mh.group(2).strip()
            cur_hdr = heading_label()
            continue
        if cur is not None:
            cur["a"] = (cur["a"] + "\n" if cur["a"] else "") + line.strip()
        else:
            plain.append(line)

    flush_plain(cur_hdr)
    push()
    return entries


_CUT_AT = ("\n", "。", "；", "|", "：", "?", "!", "？", "！", "; ", ", ")


def _clip(text: str, limit: int) -> str:
    """按 limit 截断，尽量收在换行 / 句末 / 表格竖线处，别从词或代码中间切开。"""
    text = (text or "").strip()
    if limit <= 0:
        return ""
    if len(text) <= limit:
        return text
    window = text[:limit]
    floor = int(limit * 0.6)
    best = -1
    for sep in _CUT_AT:
        pos = window.rfind(sep)
        if pos > best:
            best = pos
    if best >= floor:
        window = window[: best + 1]
    return window.rstrip() + "…"


class NotesIndex:
    """面经检索：IDF 打分挑最相关的几条，带指纹缓存。"""

    def __init__(self, notes_dir: Path) -> None:
        self.notes_dir = Path(notes_dir)
        self.entries: list[Entry] = []
        self.df: dict[str, int] = {}
        self._fingerprint = ""
        self._docs: list[NoteDoc] = []
        self.errors: list[str] = []

    def docs(self) -> list[NoteDoc]:
        if not self.notes_dir.exists():
            return []
        out: list[NoteDoc] = []
        for p in sorted(self.notes_dir.iterdir()):
            if not p.is_file() or p.suffix.lower() not in SUPPORTED:
                continue
            st = p.stat()
            out.append(NoteDoc(title=p.stem, path=p, mtime_ns=st.st_mtime_ns, size=st.st_size))
        return out

    def load(self, force: bool = False) -> "NotesIndex":
        docs = self.docs()
        fp = "|".join(f"{d.title}:{d.mtime_ns}:{d.size}" for d in docs)
        if not force and fp == self._fingerprint:
            return self

        entries: list[Entry] = []
        self.errors = []
        for d in docs:
            try:
                text = extract_text(d.path)
            except Exception as e:  # noqa: BLE001
                self.errors.append(f"{d.title}: {e}")
                continue
            for e in parse_entries(text):
                if not e.body:
                    continue
                e.doc = d.title
                # 只用提问部分做匹配：答案正文里通用词太多，参与匹配全是噪声
                e.toks = list(dict.fromkeys(tokenize(e.q or e.body[:120])))
                entries.append(e)

        df: dict[str, int] = {}
        for e in entries:
            for t in e.toks:
                df[t] = df.get(t, 0) + 1

        self.entries, self.df = entries, df
        self._docs, self._fingerprint = docs, fp
        return self

    @property
    def count(self) -> int:
        return len(self.entries)

    def search(
        self,
        question: str,
        top_n: int = 3,
        budget: int = 1200,
        qa_max: int = 500,
        min_score: float = 0.6,
    ) -> str:
        """返回可直接塞进 prompt 的参考片段；没有相关条目返回空串。"""
        if not self.entries:
            return ""
        q = (question or "").strip()

        if not q:
            picked = self.entries[:top_n]
        else:
            n = len(self.entries)
            df = self.df
            df_max = max(3, round(n * 0.08))

            def idf(t: str) -> float:
                return math.log(1 + n / (1 + df.get(t, 0)))

            def is_signal(t: str) -> bool:
                return df.get(t, 0) <= df_max and (len(t) >= 2 or any(c.isalnum() for c in t))

            qs = set(tokenize(q))
            q_syn: set[str] = set()
            for qt in qs:
                q_syn.update(_SYN_MAP.get(qt, ()))
            q_syn -= qs
            scored: list[tuple[float, Entry]] = []
            for e in self.entries:
                score, hit = 0.0, 0
                for t in e.toks:
                    if not is_signal(t):
                        continue
                    if t in qs:
                        score += idf(t)
                        hit += 1
                    elif t in q_syn:
                        score += 0.65 * idf(t)
                        hit += 1
                if not hit:
                    continue
                score /= math.sqrt(max(3, len(e.toks)))
                if e.q:
                    score += 0.02
                if score >= min_score:
                    scored.append((score, e))
            if not scored:
                return ""
            scored.sort(key=lambda x: x[0], reverse=True)
            # 弱命中也算命中：只留不低于最优分 45% 的，否则 top3×500 字全是噪声
            floor = scored[0][0] * 0.45
            picked = [e for s, e in scored if s >= floor][:top_n]

        out: list[str] = []
        left = budget
        for e in picked:
            if left <= 0:
                break
            # 拼 head + 问题行 + 正文，正文严格按剩余预算裁。（以前这里写的是 e.a 全文，
            # budget/qa_max 算完没用上，一条能塞 500+ 字，把预算吃穿。）
            head = f"【{e.doc}】" + ("\n" + e.q if e.q else "")
            room = max(0, left - len(head) - 1)
            body = _clip(e.a or e.body, min(qa_max, room))
            if not body:
                continue
            left -= len(head) + 1 + len(body)
            out.append(f"{head}\n{body}")
        return "\n\n".join(out)


# ---------------------------------------------------------------- 资料装配
@dataclass
class Profile:
    resume: str = ""
    jd: str = ""
    style: str = ""
    extra_context: str = ""
    notes: NotesIndex | None = None
    errors: list[str] = field(default_factory=list)

    def notes_count(self) -> int:
        return self.notes.count if self.notes else 0


def load_profile(base: Path | None = None, extra_context: str = "") -> Profile:
    """读 profile 目录。任何一份文件缺失都不算错，只是那句话变成「(未提供)」。"""
    base = Path(base) if base else PROFILE_DIR
    p = Profile(extra_context=extra_context, notes=NotesIndex(base / "notes"))

    for key in ("resume", "jd", "style"):
        f = find_profile_file(base, key)
        if not f:
            continue
        try:
            setattr(p, key, extract_text(f))
        except Exception as e:  # noqa: BLE001
            p.errors.append(f"{f.name}: {e}")

    try:
        p.notes.load()
        p.errors.extend(p.notes.errors)
    except Exception as e:  # noqa: BLE001
        p.errors.append(f"面经加载失败: {e}")
    return p
