# -*- coding: utf-8 -*-
"""核心逻辑：登录、枚举、回放上报、打开播放页。供 GUI 与命令行调用。"""
import json
import os
import re
import time

import requests

def _choose_app_dir():
    candidates = []
    appdata = os.environ.get("APPDATA")
    if appdata:
        candidates.append(os.path.join(appdata, "SdufeAssistant"))
    candidates.append(os.path.join(os.path.expanduser("~"), "SdufeAssistant"))
    candidates.append(os.path.dirname(os.path.abspath(__file__)))
    candidates.append(os.getcwd())
    for d in candidates:
        try:
            os.makedirs(d, exist_ok=True)
            probe = os.path.join(d, ".wprobe")
            with open(probe, "w") as f:
                f.write("")
            os.remove(probe)
            return d
        except Exception:
            continue
    return os.getcwd()


APP_DIR = _choose_app_dir()
COOKIE_FILE = os.path.join(APP_DIR, "session_cookies.json")

# 把系统临时目录重定向到可写位置，避免受限环境下 %TEMP% 不可写导致
# playwright 的 mkdtemp 报 EPERM（注意：仍无法绕过沙箱对“命名管道”的禁用）。
_TMP_DIR = os.path.join(APP_DIR, "tmp")
try:
    os.makedirs(_TMP_DIR, exist_ok=True)
    for _k in ("TMP", "TEMP", "TMPDIR"):
        os.environ[_k] = _TMP_DIR
except Exception:
    pass

MEMBER = "https://member.training.sdufe.edu.cn"
QINGDAO = "https://qingdao.training.sdufe.edu.cn"
WWW = "https://www.training.sdufe.edu.cn"
SERVICE = "https://service.training.sdufe.edu.cn"

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")


class _Null:
    def write(self, *a):
        pass

    def flush(self):
        pass

COOKIE_FILE = "session_cookies.json"


def new_session():
    s = requests.Session()
    s.headers.update({"User-Agent": UA, "Accept-Language": "zh-CN,zh;q=0.9"})
    return s


def load_session():
    s = new_session()
    try:
        with open(COOKIE_FILE, encoding="utf-8") as f:
            s.cookies.update(json.load(f))
    except FileNotFoundError:
        return None
    return s


def save_session(s):
    with open(COOKIE_FILE, "w", encoding="utf-8") as f:
        json.dump(s.cookies.get_dict(), f, ensure_ascii=False)


# ---------------------------------------------------------------- 登录
def login(idcard, name, log=lambda *a: None):
    """返回 (session, errmsg)。"""
    s = new_session()
    try:
        s.get(MEMBER + "/home/Login2", timeout=25)
    except Exception as e:
        return None, f"网络错误: {e}"

    try:
        import ddddocr
        ocr = ddddocr.DdddOcr()
    except Exception as e:
        return None, f"验证码识别模块加载失败: {e}"

    for attempt in range(1, 9):
        try:
            cap = s.get(MEMBER + "/home/GetCaptcha", timeout=25)
        except Exception as e:
            return None, f"获取验证码失败: {e}"
        text = re.sub(r"[^0-9a-zA-Z]", "", ocr.classification(cap.content))
        log(f"第 {attempt} 次验证码识别: {text!r}")
        if len(text) != 4:
            time.sleep(0.4)
            continue
        try:
            r = s.post(MEMBER + "/home/Login2", timeout=25, allow_redirects=True,
                       data={"way": "0", "LoginName": idcard, "Password": name,
                             "Captcha": text, "RememberMe": "true"})
        except Exception as e:
            return None, f"提交登录失败: {e}"
        if "/home/login" not in r.url.lower() and "/login2" not in r.url.lower():
            save_session(s)
            log("登录成功")
            return s, None
        log(f"第 {attempt} 次登录未成功，重试…")
        time.sleep(0.4)
    return None, "多次登录失败，请检查身份证号/姓名"


# ---------------------------------------------------------------- 解析
def hms_to_sec(hms):
    m = re.match(r"(\d+):(\d+):(\d+)", hms or "")
    if not m:
        return 0
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3))


def get_myclasses(s):
    """返回 [{classId, name}]，来自 /myclass/index。"""
    r = s.get(MEMBER + "/myclass/index", timeout=25)
    out = []
    for block in re.findall(r'<div class="hy_box1">([\s\S]*?)</div>', r.text):
        cid = re.search(r"classId=(\d+)", block)
        name = re.search(r"<p>\s*<a[^>]*>([^<]+)</a>", block)
        if cid and name:
            out.append({"classId": cid.group(1), "name": name.group(1).strip()})
    return out


def get_courses(s, classid):
    r = s.get(f"{QINGDAO}/Learning/Index/{classid}", timeout=25)
    out = []
    for tr in re.findall(r"<tr[^>]*class=\"td00a\"[^>]*>([\s\S]*?)</tr>", r.text):
        cid = re.search(r"OnLineListen/\d+\?courseId=(\d+)", tr)
        name = re.search(r'<a href="javascript:;">\s*([^<]+?)\s*</a>', tr)
        prog = re.search(r">\s*([\d.]+)%\s*<", tr)
        if cid and name:
            out.append({"courseId": cid.group(1),
                        "name": name.group(1).strip(),
                        "progress": float(prog.group(1)) if prog else 0.0})
    return out


def get_coursewares(s, classid, courseid):
    r = s.get(f"{QINGDAO}/Learning/OnLineListen/{classid}?courseId={courseid}", timeout=25)
    out = []
    for tr in re.findall(r"<tr[^>]*class=\"td00a\"[^>]*>([\s\S]*?)</tr>", r.text):
        link = re.search(r'href="([^"]*VideoH5[^"]*)"', tr)
        if not link:
            continue
        title = re.search(r'title="([^"]+)"', tr)
        times = re.findall(r">\s*(\d+:\d+:\d+)\s*<", tr)
        wId = re.search(r"wId=(\d+)", link.group(1))
        out.append({
            "wareId": wId.group(1) if wId else "",
            "title": title.group(1).strip() if title else "",
            "totalSec": hms_to_sec(times[0]) if len(times) > 0 else 0,
            "learnedSec": hms_to_sec(times[1]) if len(times) > 1 else 0,
            "videoUrl": link.group(1),
        })
    return out


def get_videoh5_meta(s, video_url):
    url = video_url if video_url.startswith("http") else WWW + video_url
    r = s.get(url, timeout=25)
    userid = re.search(r"var\s+userID\s*=\s*'(\d+)'", r.text)
    total = re.search(r"var\s+coursetotalTime\s*=\s*(\d+)", r.text)
    guid = re.search(r"append\('courseid',\s*'([^']+)'\)", r.text)
    wareid = re.search(r"append\('wareid',\s*(\d+)\)", r.text)
    return {
        "userid": userid.group(1) if userid else "",
        "courseGuid": guid.group(1) if guid else "",
        "totalSec": int(total.group(1)) if total else 0,
        "wareid": wareid.group(1) if wareid else "",
    }


def collect_todo(s, classid, only_course=None):
    """返回 (courses, todo)；todo = [(course, [pending courseware...])]。"""
    courses = get_courses(s, classid)
    todo = [c for c in courses if c["progress"] < 100]
    if only_course:
        todo = [c for c in todo if c["courseId"] == only_course]
    result = []
    for c in todo:
        wares = get_coursewares(s, classid, c["courseId"])
        pending = [w for w in wares if w["totalSec"] - w["learnedSec"] > 0]
        if pending:
            result.append((c, pending))
    return courses, result


# ---------------------------------------------------------------- 回放上报
def report_time(s, meta, classid, deltatime, videopos):
    data = {
        "userid": meta["userid"],
        "classid": str(classid),
        "courseid": meta["courseGuid"],
        "deltatime": str(deltatime),
        "videopos": str(videopos),
        "wareid": meta["wareid"],
    }
    return s.post(SERVICE + "/home/SetTimePcH5", data=data, timeout=25)


def replay_class(s, classid, only_course, chunk, delay, log, should_stop):
    """回放上报接口刷课。log(msg) 输出，should_stop() 返回 True 则中断。"""
    courses, todo = collect_todo(s, classid, only_course)
    log(f"班级 {classid} 共 {len(courses)} 门课：")
    for c in courses:
        mark = "[完成]" if c["progress"] >= 100 else "[未完成]"
        log(f"  {mark} {c['progress']:6.2f}%  {c['name']}")
    if not todo:
        log("没有未完成课程。")
        return

    total_left = sum(w["totalSec"] - w["learnedSec"] for _, ws in todo for w in ws)
    log(f"未完成课件 {sum(len(ws) for _, ws in todo)} 个，合计约 {total_left/3600:.2f} 小时。")

    for c, wares in todo:
        if should_stop():
            log("已手动停止。")
            return
        log(f"== 课程 {c['courseId']} {c['name']} ({c['progress']}%) ==")
        for w in wares:
            if should_stop():
                log("已手动停止。")
                return
            remain = w["totalSec"] - w["learnedSec"]
            log(f"  课件 {w['wareId']} {w['title']} 剩 {remain}s")
            meta = get_videoh5_meta(s, w["videoUrl"])
            pos = w["learnedSec"]
            left = remain
            while left > 0:
                if should_stop():
                    log("已手动停止。")
                    return
                step = min(chunk, left)
                try:
                    r = report_time(s, meta, classid, step, pos + step)
                    log(f"    上报 {step}s -> HTTP {r.status_code}")
                except Exception as e:
                    log(f"    上报失败: {e}")
                    time.sleep(1)
                    continue
                left -= step
                pos += step
                time.sleep(delay)
        try:
            c2 = next((x for x in get_courses(s, classid)
                       if x["courseId"] == c["courseId"]), None)
            if c2:
                log(f"  课程 {c['courseId']} 进度 -> {c2['progress']:.2f}%")
        except Exception as e:
            log(f"  刷新进度失败: {e}")
    log("全部处理完成。")


def open_play_pages(s, classid, only_course, log, should_stop):
    """真实播放：枚举未完成课件，返回其 H5 播放页 URL 列表（由 GUI 打开浏览器）。"""
    courses, todo = collect_todo(s, classid, only_course)
    urls = []
    for c, wares in todo:
        log(f"== 课程 {c['courseId']} {c['name']} ({c['progress']}%) ==")
        for w in wares:
            remain = w["totalSec"] - w["learnedSec"]
            u = w["videoUrl"] if w["videoUrl"].startswith("http") else WWW + w["videoUrl"]
            urls.append((c["name"], w["title"], u, remain))
            log(f"  课件 {w['wareId']} {w['title']} 剩 {remain}s")
    return urls


def play_class(s, classid, only_course, log, should_stop):
    """真实播放（Playwright）：打开 H5 页真实播完。需已安装 playwright+chromium。"""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        log("真实播放需要 Playwright，请先安装：")
        log("  pip install playwright && playwright install chromium")
        return

    _, todo = collect_todo(s, classid, only_course)
    if not todo:
        log("没有未完成课程。")
        return
    total_left = sum(w["totalSec"] - w["learnedSec"] for _, ws in todo for w in ws)
    log(f"真实播放共 {sum(len(ws) for _, ws in todo)} 个课件，"
        f"预计真实耗时约 {total_left/3600:.2f} 小时，请保持窗口不关闭。")

    with open(COOKIE_FILE, encoding="utf-8") as f:
        cookies = json.load(f)

    # 登录凭证名字本身带前导点 .sctrainingauth，且域名是根域 training.sdufe.edu.cn，
    # 对 www/qingdao/member/service 所有子站有效。acw_tc / ASP.NET_SessionId
    # 是各子站自己的，首次访问时服务器会自行下发，无需（也不应）注入。
    auth = cookies.get(".sctrainingauth") or cookies.get("sctrainingauth")
    if not auth:
        log("未找到登录凭证，请先在界面重新登录。")
        return

    with sync_playwright() as p:
        browser = None
        used = None
        # 优先用系统自带浏览器（Windows 必装 Edge），无需额外下载 Chromium
        for channel in ("msedge", "chrome"):
            try:
                browser = p.chromium.launch(channel=channel, headless=False)
                used = channel
                break
            except Exception:
                continue
        if browser is None:
            try:
                browser = p.chromium.launch(headless=False)
                used = "chromium"
            except Exception as e:
                log(f"无法启动浏览器: {e}")
                log("请确认系统已安装 Microsoft Edge 或 Google Chrome。")
                return
        log(f"已启动浏览器（{used}）。")
        context = browser.new_context(user_agent=UA)
        try:
            context.add_cookies([{
                "name": ".sctrainingauth", "value": auth,
                "domain": ".training.sdufe.edu.cn", "path": "/",
            }])
        except Exception as e:
            log(f"注入登录凭证失败: {e}")
        page = context.new_page()
        for c, wares in todo:
            if should_stop():
                log("已手动停止。")
                break
            log(f"== 播放课程 {c['courseId']} {c['name']} ==")
            for w in wares:
                if should_stop():
                    log("已手动停止。")
                    break
                remain = w["totalSec"] - w["learnedSec"]
                url = w["videoUrl"] if w["videoUrl"].startswith("http") else WWW + w["videoUrl"]
                log(f"  播放课件 {w['wareId']} {w['title']}，约 {remain}s …")
                video = None
                try:
                    page.goto(url, wait_until="domcontentloaded", timeout=60000)
                    video = page.locator("video").first
                    # 等待 video 元素挂载（不要求 visible：Chimee 的 video 可能 0 尺寸/被遮挡）
                    video.wait_for(state="attached", timeout=45000)
                    video.evaluate("v => { v.muted = true; try { v.play(); } catch(e) {} }")
                    try:
                        st = video.evaluate("v => ({d: v.duration, p: v.paused, r: v.readyState, s: (v.currentSrc||'').slice(0,50)})")
                        log(f"    视频就绪：时长 {st['d']:.0f}s paused={st['p']} readyState={st['r']} src={st['s']}")
                    except Exception:
                        log("    视频就绪，已开始播放。")
                except Exception as e:
                    log(f"    等待视频失败（可能需要手动点击播放）: {e}")
                waited = 0
                while waited < remain and not should_stop():
                    time.sleep(30)
                    waited += 30
                    if video is not None:
                        try:
                            video.evaluate("v => { if (v.paused) { v.muted = true; try { v.play(); } catch(e) {} } }")
                        except Exception:
                            video = None  # 元素可能被重建，下次循环重新定位
                page.close()
                page = context.new_page()
        browser.close()
    log("播放完成。")
