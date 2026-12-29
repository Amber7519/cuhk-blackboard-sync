"""Read-only Blackboard course and attachment access, scoped to CUHK Hong Kong."""
from __future__ import annotations

import json
import os
import re
import shutil
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urljoin, urlsplit

from filing import File, file_kind, folder_name, SaveError

BASE = "https://blackboard.cuhk.edu.hk"
MEMBERSHIPS = "/learn/api/v1/users/me/memberships?expand=course&limit=100"
CONTENT = "/learn/api/public/v1/courses/{}/contents"


class SiteError(Exception):
    pass


class Stopped(Exception):
    pass


def internal(ref):
    full = urljoin(BASE + "/", str(ref).strip())
    parts = urlsplit(full)
    if parts.scheme != "https" or parts.netloc.lower() != urlsplit(BASE).netloc or "\\" in full:
        raise SiteError("已忽略校外链接")
    return full


def valid_id(value):
    return bool(re.fullmatch(r"[_a-zA-Z0-9-]+", str(value or "")))


@dataclass(frozen=True)
class Course:
    id: str
    code: str
    title: str

    @property
    def folder(self):
        return folder_name(self.code, self.title, self.id)


class Embedded(HTMLParser):
    def __init__(self, title):
        super().__init__()
        self.title = title
        self.found = {}

    def add(self, url, name=""):
        if not url:
            return
        try:
            full = internal(str(url).replace("@X@EmbeddedFile.requestUrlStub@X@", "/"))
            path = urlsplit(full).path
        except (SiteError, ValueError):
            return
        if not path.startswith("/bbcswebdav/") or ".." in unquote(path).split("/"):
            return
        leaf = unquote(path.rsplit("/", 1)[-1])
        if re.match(r"^(?:xid-|pid-|rid-)", leaf):
            leaf = ""
        if (not name or name.casefold() in {"download", "下载", "下載", "open"}
                or (file_kind(leaf) and not file_kind(name))):
            name = leaf or self.title
        self.found.setdefault(path, (name, full))

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if a.get("data-bbfile"):
            try:
                info = json.loads(a["data-bbfile"])
                if isinstance(info, dict):
                    self.add(info.get("resourceUrl"), info.get("linkName") or info.get("fileName"))
            except (TypeError, ValueError):
                pass
        if tag == "a":
            self.add(a.get("href"), a.get("download") or a.get("title"))
        if tag in {"object", "embed", "iframe"}:
            self.add(a.get("src") or a.get("data"), a.get("title"))


class Reader:
    def __init__(self, context, notify, stop):
        self.context = context
        self.notify = notify
        self.stop = stop

    def checkpoint(self):
        if self.stop.is_set():
            raise Stopped()

    def request(self, url, binary=False):
        self.checkpoint()
        target = internal(url)
        try:
            response = self.context.request.get(
                target, timeout=120000 if binary else 25000, fail_on_status_code=False,
                headers={"Accept": "*/*" if binary else "application/json"}, max_redirects=8)
        except Exception as exc:
            raise SiteError("连接失败，请检查网络以及登录窗口是否仍开启") from exc
        try:
            self.checkpoint()
            if response.status in (401, 403):
                raise SiteError(f"无权读取或需要重新登录（HTTP {response.status}）")
            if response.status not in (200, 203):
                raise SiteError(f"请求失败（HTTP {response.status}）")
            if binary:
                if urlsplit(response.url).scheme != "https":
                    raise SaveError("已跳过非 HTTPS 文件")
                return response.body(), response.headers
            try:
                obj = response.json()
            except (ValueError, UnicodeError) as exc:
                raise SiteError("未收到课程数据，请在 Edge 完成 CUHK Login") from exc
            if not isinstance(obj, (dict, list)):
                raise SiteError("本校数据格式与预期不同")
            return obj
        finally:
            response.dispose()

    def download(self, url):
        if not re.match(r"^/(?:bbcswebdav/|learn/api/public/v1/courses/[\w-]+/contents/[\w-]+/attachments/[\w-]+/download$)", urlsplit(internal(url)).path):
            raise SaveError("已跳过不支持的链接")
        return self.request(url, binary=True)

    def pages(self, url):
        seen = set()
        while url:
            current = internal(url)
            if current in seen or len(seen) > 500:
                raise SiteError("分页链接异常，已停止翻页")
            seen.add(current)
            payload = self.request(current)
            if isinstance(payload, list):
                yield from payload
                break
            records = payload.get("results")
            if not isinstance(records, list):
                raise SiteError("课程数据缺少列表")
            yield from records
            link = (payload.get("paging") or {}).get("nextPage")
            url = urljoin(current, link) if link else ""
            if url and not urlsplit(url).path.startswith("/learn/api/"):
                raise SiteError("已停止读取异常分页链接")

    def courses(self):
        courses = {}
        try:
            for row in self.pages(MEMBERSHIPS):
                c = row.get("course") or {}
                cid = c.get("id") or row.get("courseId")
                if valid_id(cid) and c.get("organization") is not True:
                    code = c.get("courseId") or ""
                    courses[cid] = Course(cid, code, c.get("name") or c.get("displayName") or code or cid)
        except SiteError as exc:
            self.notify(str(exc) + "。尝试从已打开的课程页面识别。")
        # Fall back to course links that the student has already loaded.
        for page in self.context.pages:
            if not page.url.startswith(BASE + "/"):
                continue
            try:
                links = page.eval_on_selector_all('a[href*="/ultra/courses/"]',
                    "els => els.map(e => [e.href, (e.innerText || e.title || '').trim()])")
                links.append([page.url, page.title()])
                for link, title in links:
                    m = re.match(re.escape(BASE) + r"/ultra/courses/(_\d+_\d+)(?:/|$|\?)", link)
                    if m and m[1] not in courses:
                        courses[m[1]] = Course(m[1], "", title.strip()[:100] or m[1])
            except Exception:
                continue
        if not courses:
            raise SiteError("暂未找到课程。请登录后在 Edge 打开 Courses 或一门课，再点「读取课程」。")
        return list(courses.values())

    def scan(self, course, add):
        if not valid_id(course.id):
            raise SiteError("无法识别课程编号")
        base = CONTENT.format(course.id)
        visited, sources, failed = set(), set(), []

        def warn(title, exc):
            failed.append(title)
            self.notify(f"{title} · {exc}")

        def emit(name, trail, url, rev, assignment):
            key = course.id + ":" + urlsplit(url).path
            if key in sources:
                return
            sources.add(key)
            add(File(course.folder, name, trail, url, key, rev, assignment))

        def visit(listing, parents, inside_assignment=False):
            if len(parents) > 32:
                warn(course.title, "目录层数超过 32")
                return
            for item in self.pages(listing + "?limit=100"):
                self.checkpoint()
                cid = item.get("id")
                if not valid_id(cid) or cid in visited:
                    continue
                visited.add(cid)
                available = (item.get("availability") or {}).get("available")
                if available in ("No", False) or item.get("isAvailable") is False:
                    continue
                ch = item.get("contentHandler") or {}
                kind = (ch.get("id") or "").lower()
                # Never start a test, launch an external tool or create an attempt.
                if any(part in kind for part in ("x-bb-test", "x-bb-survey", "x-bb-blti", "x-bb-externallink")):
                    continue
                assignment = inside_assignment or "assignment" in kind or ch.get("isAssignment") is True
                title = item.get("title") or cid
                trail = parents + (title,)
                if title == "ultraDocumentBody" and parents:
                    trail = parents
                    title = parents[-1]
                self.notify(" / ".join([course.code or course.title, *trail]))
                path = base + "/" + cid
                rev = str(item.get("modified") or "")
                is_folder = kind.endswith(("x-bb-folder", "x-bb-lesson", "x-bb-learning-module"))
                if item.get("hasChildren") or is_folder:
                    try:
                        visit(path + "/children", trail, assignment)
                    except SiteError as exc:
                        warn(title, exc)
                names = set()
                if not is_folder:
                    try:
                        for att in self.pages(path + "/attachments?limit=100"):
                            aid = att.get("id")
                            if not valid_id(aid):
                                continue
                            name = att.get("fileName") or att.get("name") or title
                            url = path + f"/attachments/{aid}/download"
                            emit(name, trail, url, str(att.get("modified") or rev), assignment)
                            names.add(name.casefold())
                    except SiteError as exc:
                        warn(title, exc)
                html = item.get("body")
                if html is None and kind.endswith("x-bb-document"):
                    try:
                        html = self.request(path).get("body")
                    except SiteError as exc:
                        warn(title, exc)
                if isinstance(html, str) and html:
                    embedded = Embedded(title)
                    embedded.feed(html)
                    for name, url in embedded.found.values():
                        if name.casefold() not in names:
                            emit(name, trail, url, rev, assignment)

        try:
            visit(base, ())
        except SiteError as exc:
            warn(course.title, exc)
        if not sources or failed:
            # Fallback for campuses where a REST listing is disabled.
            for page in self.context.pages:
                if not re.match(re.escape(BASE) + "/ultra/courses/" + re.escape(course.id) + r"(?:/|$)", page.url):
                    continue
                for frame in page.frames:
                    if not frame.url.startswith(BASE + "/"):
                        continue
                    try:
                        fragments = frame.eval_on_selector_all(
                            'a[href*="bbcswebdav/"], [data-bbfile]',
                            "els => els.map(e => e.outerHTML)")
                    except Exception:
                        continue
                    for fragment in fragments:
                        parser = Embedded(course.title)
                        parser.feed(fragment)
                        for name, url in parser.found.values():
                            emit(name, ("当前打开的页面",), url, "", False)
        return len(failed)


class Session:
    def __init__(self):
        self.driver = self.browser = self.context = None
        self.home = Path(os.environ["LOCALAPPDATA"]) / "CUHK-Sync"
        self.profile = self.home / "EdgeProfile"

    def _check_profile(self):
        if (not self.home.is_absolute() or self.profile != self.home / "EdgeProfile"
                or self.home.name != "CUHK-Sync" or self.home.is_symlink() or self.home.is_junction()
                or self.profile.is_symlink() or self.profile.is_junction()
                or self.profile.resolve().parent != self.home.resolve()):
            raise SiteError("专用浏览器目录异常，未访问该目录。")

    def connected(self):
        return bool(self.context and self.browser and self.browser.is_connected() and self.context.pages)

    def at_blackboard(self):
        """Process outstanding navigations without reading the sign-in form."""
        if not self.connected():
            return False
        try:
            self.context.pages[0].wait_for_timeout(50)
        except Exception:
            return False
        return any(p.url.startswith(BASE + "/ultra/") for p in self.context.pages)

    def open(self):
        self.close()
        self._check_profile()
        marker = self.home / "profile-v1"
        if not marker.is_file():
            if self.profile.exists():
                raise SiteError("专用目录里已有其他浏览器资料，未打开。")
            self.home.mkdir(parents=True, exist_ok=True)
            marker.write_text("CUHK-Sync", encoding="ascii")
        try:
            from playwright.sync_api import sync_playwright
            self.driver = sync_playwright().start()
            # Edge manages the dedicated profile. Never serialize or copy login tokens.
            self.context = self.driver.chromium.launch_persistent_context(
                str(self.profile), channel="msedge", headless=False, chromium_sandbox=True,
                no_viewport=True, accept_downloads=False, timeout=25000,
                args=["--restore-last-session"])
            self.browser = self.context.browser
            pages = self.context.pages
            page = next((p for p in pages if p.url == "about:blank"), None) or self.context.new_page()
            for p in pages:
                if p is not page and p.url == "about:blank":
                    p.close()
        except ImportError as exc:
            self.close()
            raise SiteError("找不到 Playwright。请用「启动.cmd」启动并安装组件。") from exc
        except Exception as exc:
            self.close()
            raise SiteError("无法启动专用 Edge。请关闭重复打开的下载工具，再重试。") from exc
        try:
            page.goto(BASE + "/", wait_until="commit", timeout=35000)
            page.bring_to_front()
        except Exception as exc:
            raise SiteError("网站暂未打开，请检查网络并在 Edge 中刷新。") from exc

    def forget(self):
        """Only called after the user confirms clearing this tool's dedicated profile."""
        self.close()
        self._check_profile()
        if not self.profile.exists():
            return
        marker = self.home / "profile-v1"
        if not marker.is_file() or marker.read_text(encoding="ascii") != "CUHK-Sync":
            raise SiteError("无法确认浏览器资料的来源，未清除。")
        try:
            shutil.rmtree(self.profile)
        except OSError as exc:
            raise SiteError("未能完整清除登录状态。请关闭专用 Edge 窗口后重试。") from exc

    def close(self):
        if self.context:
            try:
                # Restore a blank tab next time instead of replaying course or SSO URLs.
                if self.connected():
                    pages = self.context.pages
                    self.context.new_page()
                    for old in pages:
                        old.close(run_before_unload=False)
            except Exception:
                pass
            try:
                self.context.close()
            except Exception:
                pass
        if self.driver:
            try:
                self.driver.stop()
            except Exception:
                pass
        self.driver = self.browser = self.context = None
