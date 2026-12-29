"""Course folders, classification and non-destructive local saves."""
from __future__ import annotations

import hashlib
import os
import json
import re
import sqlite3
import tempfile
import unicodedata
from dataclasses import dataclass
from email.message import Message
from pathlib import Path

CATEGORIES = {"lectures": "课件", "assignments": "作业", "tutorials": "辅导 / 实验",
              "code": "代码", "data": "数据", "images": "图片", "media": "音视频",
              "archives": "压缩包", "other": "其他"}
EXTENSIONS = {
    "code": frozenset((".sql .psql .plsql .hql .tsql .py .pyw .pyi .pyx .ipynb .r .rmd .rproj "
                       ".qmd .jl .m .mlx .sas .do .ado .sps .scala .nb .wl .stan .c .cc .cpp .cxx "
                       ".h .hpp .hxx .cs .java .kt .kts .groovy .js .mjs .cjs .ts .jsx .tsx .vue .css .scss "
                       ".go .rs .swift .sh .bash .zsh .ps1 .bat .cmd .lua .rb .php .pl .pm .dart .vb "
                       ".cu .f .f90 .for .hs .ml .v .vhd .vhdl .asm .s .clj .lisp .tcl .tex .smcl").split()),
    "data": frozenset((".csv .tsv .xlsx .xls .xlsm .xlsb .ods .et .ett .numbers .tab .psv .parquet .feather .arrow "
                       ".json .jsonl .ndjson .xml .yaml .yml .dta .sav .zsav .por .sas7bdat .xpt .rds .rda .rdata "
                       ".mat .npy .npz .h5 .hdf5 .hdf .nc .nc4 .sqlite .sqlite3 .db .db3 .duckdb .mdb .accdb "
                       ".dbf .pkl .pickle .joblib .arff .orc .avro .geojson .shp .gpkg .kml .kmz .gpx .pbix "
                       ".twb .twbx .hyper .pt .pth .onnx .savf .vcf .dat .n3 .ttl .mtx").split()),
    "images": frozenset((".jpg .jpeg .png .gif .webp .avif .heic .heif .bmp .tif .tiff .svg .ico "
                         ".psd .ai .eps .jp2 .dng .raw").split()),
    "media": frozenset((".mp3 .m4a .wav .aac .flac .opus .ogg .oga .wma .aif .aiff .mp4 .m4v .mov "
                        ".mkv .avi .webm .mpeg .mpg .wmv .flv .ogv .3gp .m2ts .vtt .srt").split()),
    "archives": frozenset((".zip .7z .rar .gz .gzip .tar .tgz .bz2 .tbz2 .xz .txz .zst .lz4 "
                           ".cab .iso .jar .war .whl .tarball").split()),
}
DOCUMENTS = frozenset((".pdf .doc .docx .docm .odt .ppt .pps .ppsx .pptx .pptm .odp .pages .key .keynote "
                       ".rtf .md .txt .text .html .htm .epub .mobi .wps .dps .one .xps .chm").split())


def file_kind(name):
    path = Path(unicodedata.normalize("NFKC", name).casefold())
    if path.suffix in EXTENSIONS["archives"]:
        inner = path.with_suffix("").suffix
        if inner in EXTENSIONS["data"]:
            return "data"
        if inner in EXTENSIONS["code"]:
            return "code"
        return "archives"
    return next((kind for kind, exts in EXTENSIONS.items() if path.suffix in exts), None)
HW = r"(?:hw|home[\s_-]*work|assign(?:ment)?s?|asm|problem[\s_-]*sets?|pset|作[业業]|功課|功课|習題|习题)"
NUMBER = re.compile(rf"(?<![a-z]){HW}[\s._:#第-]*0*(\d{{1,3}})(?!\d)|第\s*0*(\d{{1,3}})\s*(?:次|份)?\s*(?:作[业業]|功[課课])", re.I)
RULES = (
    ("assignments", re.compile(rf"(?<![a-z])(?:{HW}|assessments?|(?:group[\s_-]*)?projects?|coursework)(?![a-z])|作[业業]|功[课課]|習題|习题|小[組组][項项]目", re.I)),
    ("code", re.compile(r"(?<![a-z])(?:source[\s_-]*)?(?:codes?|scripts?|notebooks?)(?![a-z])|代[碼码]|程式碼", re.I)),
    ("data", re.compile(r"(?<![a-z])(?:data[\s_-]*sets?|raw[\s_-]*data|data[\s_-]*files?|data)(?![a-z])|[数數][据據]|資料集", re.I)),
    ("tutorials", re.compile(r"(?<![a-z])(?:tut(?:orial)?s?|labs?|laborator(?:y|ies)|recitations?|practicals?|workshops?)(?![a-z])|[實实][驗验]|[輔辅][導导]|指[導导]|導修|导修|[練练][習习]課", re.I)),
    ("lectures", re.compile(r"(?<![a-z])(?:lec(?:ture)?s?|slides?|notes?|handouts?|pptx?)(?![a-z])|[課课]件|[講讲][義义]|[講讲]稿|投影片", re.I)),
)


def classify(name: str, trail: tuple[str, ...], assignment=False):
    """File formats beat a generic parent like Lecture 3 or Course Materials."""
    kind = file_kind(name)
    if kind and kind != "archives":
        return kind, ""
    ext = Path(name).suffix.casefold()
    plain = ext in (".txt", ".text", ".md", "")
    labels = [Path(name).stem, *reversed(trail)]
    labels = [unicodedata.normalize("NFKC", s) for s in labels]
    category = "assignments" if assignment else None
    for s in labels:
        if category:
            break
        category = next((key for key, rule in RULES if (plain or key not in {"code","data"}) and rule.search(s)), None)
    if category == "assignments":
        for s in labels:
            if m := NUMBER.search(s):
                return category, str(int(m.group(1) or m.group(2)))
    if kind == "archives" and category not in ("assignments", "tutorials"):
        return "archives", ""
    if ext and not kind and ext not in DOCUMENTS and category in (None, "lectures"):
        return "other", ""
    return category or "lectures", ""


def clean(value: str, cap=90, fallback="file"):
    s = re.sub(r'[\x00-\x1f<>:"/\\|?*\u202a-\u202e\u2066-\u2069]', "_", str(value))
    s = re.sub(r"\s+", " ", s).strip(" .") or fallback
    ext = Path(s).suffix
    if len(s) > cap:
        ext = ext if len(ext) <= 12 else ""
        s = s[:cap-len(ext)].rstrip(" .") + ext
    if re.fullmatch(r"(?i:CON|PRN|AUX|NUL|COM[0-9¹²³]|LPT[0-9¹²³]|CONIN\$|CONOUT\$)", s.split(".")[0].rstrip()):
        s = "_" + s
    return s


def folder_name(code, title, cid):
    # Keep the section / term portion of the course code when available.
    code = clean(code or title or "CUHK", 50)
    tag = clean(cid, 20).strip("_")
    return f"{code} [{tag}]" if tag else code


@dataclass
class File:
    course: str
    name: str
    trail: tuple[str, ...]
    source: str
    uid: str
    revision: str = ""
    assignment: bool = False
    local: bool = False
    checked: bool = True
    manual: bool = False
    prior_id: str = ""

    def __post_init__(self):
        self.course = clean(self.course, 75)
        self.name = clean(self.name)
        self.category, self.hw = classify(self.name, self.trail, self.assignment)

    def resolve_name(self, name):
        changed = self.name != name
        self.name = name
        if not self.manual and changed:
            self.category, self.hw = classify(name, self.trail, self.assignment)

    @property
    def directory(self):
        if self.category not in CATEGORIES:
            raise ValueError("未知类型")
        path = Path(self.course, self.category)
        if self.category == "assignments" and re.fullmatch(r"[0-9]{1,3}", self.hw):
            path /= "hw" + self.hw
        return path


def local_files(folder):
    for path in folder.rglob("*"):
        rel = path.relative_to(folder)
        if any(part.startswith(".") or part.startswith("~$") for part in rel.parts):
            continue
        if not path.is_file() or not path.resolve().is_relative_to(folder):
            continue
        stat = path.stat()
        yield File(folder.name, path.name, rel.parts[:-1], str(path), str(path),
                   f"{stat.st_size}-{stat.st_mtime_ns}", local=True)


class SaveError(Exception):
    pass


def proposed_name(name, headers, data):
    mime = headers.get("content-type", "").split(";")[0].strip().lower()
    head = data[:1024].lstrip(b"\xef\xbb\xbf \r\n\t").lower()
    if not data or mime in ("text/html", "application/xhtml+xml", "application/problem+json") or re.match(br"(?:<!--.*?-->\s*)*<(?:!doctype\s+html|html\b|head\b|body\b|form\b)", head, re.S):
        raise SaveError("返回空文件或网页，请检查登录状态和文件权限")
    msg = Message()
    msg["Content-Disposition"] = headers.get("content-disposition", "")
    remote = msg.get_filename()
    if remote and (not Path(name).suffix or (file_kind(remote) and not file_kind(name))):
        name = clean(remote)
    if mime == "application/json" and not remote:
        if Path(name).suffix.lower() not in (".ipynb", ".json", ".geojson", ".jsonl", ".ndjson"):
            raise SaveError("服务器返回接口消息，已跳过")
        try:
            obj = json.loads(data) if not name.lower().endswith((".jsonl", ".ndjson")) else None
        except (ValueError, UnicodeError) as exc:
            raise SaveError("返回的 JSON 格式不正确") from exc
        if isinstance(obj, dict) and ("error" in obj or ("status" in obj and "message" in obj)):
            raise SaveError("服务器返回错误信息，已跳过")
        if name.lower().endswith(".ipynb") and (not isinstance(obj, dict) or "nbformat" not in obj):
            raise SaveError("返回的内容不是 Jupyter 笔记本")
    if not Path(name).suffix:
        name += { "application/pdf": ".pdf", "application/zip": ".zip",
                  "text/plain": ".txt", "text/csv": ".csv", "image/jpeg": ".jpg",
                  "text/tab-separated-values": ".tsv", "application/sql": ".sql",
                  "text/x-sql": ".sql", "text/x-python": ".py", "application/x-ipynb+json": ".ipynb",
                  "application/vnd.ms-excel": ".xls",
                  "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": ".xlsx",
                  "image/png": ".png", "application/vnd.openxmlformats-officedocument.presentationml.presentation": ".pptx",
                  "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx" }.get(mime, "")
    if name.lower().endswith(".pdf") and b"%PDF-" not in data[:1024]:
        raise SaveError("返回的内容不是 PDF，已跳过")
    return clean(name)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


class Library:
    def __init__(self, root):
        self.root = Path(root).expanduser().resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        db = self.root / ".cuhk-files.sqlite3"
        if db.is_symlink():
            raise SaveError("记录文件不能为链接")
        self.db = sqlite3.connect(db)
        self.db.execute("CREATE TABLE IF NOT EXISTS files (id TEXT PRIMARY KEY, revision TEXT, path TEXT, checksum TEXT)")

    def close(self):
        self.db.close()

    def misplaced(self):
        """Preview only known downloads in lectures with a clear type by extension."""
        for key, rel in self.db.execute("SELECT id,path FROM files ORDER BY path"):
            parts = Path(rel).parts
            if len(parts) != 3 or parts[1] != "lectures" or not file_kind(parts[2]):
                continue
            path = self.root / rel
            if (path.is_file() and not path.is_symlink() and path.resolve().is_relative_to(self.root)
                    and clean(parts[0], 75) == parts[0]):
                item = File(parts[0], parts[2], ("lectures",), str(path), key, local=True, prior_id=key)
                if item.category != "lectures":
                    yield item

    def relocate(self, item):
        """Windows rename is non-replacing. Never silently replace another file."""
        source = Path(item.source)
        old = self.db.execute("SELECT path FROM files WHERE id=?", (item.prior_id,)).fetchone()
        if (not old or source != self.root/old[0] or source.parent != self.root/item.course/"lectures"
                or not source.is_file() or source.is_symlink() or not source.resolve().is_relative_to(self.root)):
            raise SaveError("原文件或保存位置已改变，请重新扫描旧文件")
        directory = self.root/item.directory
        if not directory.resolve().is_relative_to(self.root):
            raise SaveError("目标目录指向保存位置以外")
        directory.mkdir(parents=True, exist_ok=True)
        target = directory/source.name
        if source == target:
            return "已跳过", source
        if target.exists() or target.is_symlink():
            raise SaveError("目标已存在同名文件，两个文件均保留在原处")
        if os.name != "nt":
            raise SaveError("移动旧文件仅支持 Windows")
        moved = False
        try:
            with self.db:
                self.db.execute("UPDATE files SET path=? WHERE id=?",
                                (str(target.relative_to(self.root)), item.prior_id))
                source.rename(target)
                moved = True
        except Exception:
            if moved:
                target.rename(source)
            raise
        return "已归类", target

    def save(self, item, fetch, recheck=False):
        if item.prior_id:
            return self.relocate(item)
        key = hashlib.sha256(item.uid.encode()).hexdigest()
        old = self.db.execute("SELECT revision,path,checksum FROM files WHERE id=?", (key,)).fetchone()
        previous = None
        if old:
            rev, path, recorded = old
            last = self.root / path
            if (not file_kind(item.name) and file_kind(last.name) and item.revision and rev == item.revision
                    and not item.manual and last.parent.parent == self.root / item.course):
                item.resolve_name(last.name)
            if (last.parent == self.root / item.directory and last.resolve().is_relative_to(self.root)
                    and not last.is_symlink() and last.is_file() and
                    (item.manual or classify(last.name, item.trail, item.assignment)[0] == item.category)):
                if item.revision and item.revision == rev and not recheck:
                    return "已跳过", last
                previous = last
        if item.local:
            data, headers = Path(item.source).read_bytes(), {}
            name = item.name
        else:
            data, headers = fetch(item.source)
            name = proposed_name(item.name, headers, data)
            item.resolve_name(name)
        directory = self.root / item.directory
        if not directory.resolve().is_relative_to(self.root):
            raise SaveError("分类目录指向保存位置以外")
        directory.mkdir(parents=True, exist_ok=True)
        if previous and previous.parent != directory:
            previous = None
        checksum = hashlib.sha256(data).hexdigest()
        if previous and recorded == checksum:
            dest, result = previous, "已跳过"
        else:
            dest = directory / name
            number = 1
            while dest.exists() or dest.is_symlink():
                if not dest.is_symlink() and dest.is_file() and dest.stat().st_size == len(data) and digest(dest) == checksum:
                    result = "已跳过"
                    break
                number += 1
                dest = directory / f"{Path(name).stem} ({number}){Path(name).suffix}"
            else:
                # No replace: a concurrent download or a student's edits always win.
                with tempfile.NamedTemporaryFile(dir=directory, suffix=".part", delete=False) as tmp:
                    temp = Path(tmp.name)
                    try:
                        tmp.write(data)
                        tmp.close()
                        if os.name == "nt":
                            os.rename(temp, dest)
                        else:
                            os.link(temp, dest)
                    finally:
                        temp.unlink(missing_ok=True)
                result = "已保存" if number == 1 else "已另存"
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO files VALUES (?,?,?,?)",
                            (key, item.revision, str(dest.relative_to(self.root)), checksum))
        return result, dest
