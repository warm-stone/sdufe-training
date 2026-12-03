# -*- coding: utf-8 -*-
"""
山财培训网(青岛) 继续教育 —— 自动学习脚本（已按真实接口逆向）
================================================================
原理（已实测逆向）：
  1) 登录  POST member.training.sdufe.edu.cn/home/Login2
     字段 way/LoginName/Password/Captcha；验证码为 4 位 JPEG（ddddocr 识别）。
  2) 学习入口 member /myclass/index → /myclass/learn/1?classId=X
     302 到 qingdao.training.sdufe.edu.cn/Learning/Index/{classId}
  3) 课程列表 /Learning/Index/{classId} → 每门课"听课进度"
     课件列表 /Learning/OnLineListen/{classId}?courseId=C → 每个课件(wareId)的
     总时长 / 已学时长 / H5听课链接
  4) H5 播放页 www.training.sdufe.edu.cn/Course/VideoH5/{classId}?cId=C&wId=W
     里面 JS 用 setInterval 每秒把"已学秒数"累加到 localStorage，每 300 秒
     (或暂停/关闭) 通过
         POST https://service.training.sdufe.edu.cn/home/SetTimePcH5
     上报：userid, classid, courseid(课件GUID), deltatime(秒), videopos, wareid

两种刷课方式（二选一）：
  replay —— 直接回放上报接口：快（几分钟刷完十几小时学时），但有被回查作废
            及影响会计诚信记录的风险。运行时会有警告并要求确认。
  play   —— 真实播放：用 Playwright 打开 H5 播放页真实播完，最稳，耗时=课程时长。

用法：
  python auto_study.py login                    # 登录并缓存 cookie（需 ddddocr）
  python auto_study.py run 6544 --dry-run       # 只看要刷什么，不上报
  python auto_study.py run 6544                 # 交互选择方式后执行
  python auto_study.py run 6544 --method replay --yes   # 直接回放（跳过确认）
  python auto_study.py run 6544 --method play           # 真实播放
  python auto_study.py run 6544 --course 531            # 只处理某门课

依赖：
  基础：pip install requests ddddocr
  真实播放(play) 额外需要：pip install playwright && playwright install chromium
"""
import argparse
import json
import re
import sys
import time

try:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass

import requests

MEMBER = "https://member.training.sdufe.edu.cn"
QINGDAO = "https://qingdao.training.sdufe.edu.cn"
WWW = "https://www.training.sdufe.edu.cn"
SERVICE = "https://service.training.sdufe.edu.cn"

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")

COOKIE_FILE = "session_cookies.json"

WARN_REPLAY = """
==============================================================
⚠️  警告：你选择了「直接回放上报接口」。
    它会跳过真实播放，直接把学习时长写入你的继续教育记录。
    该记录会自动同步到「全国会计人员统一服务管理平台」（财政部系统），
    若被抽查可能作废学时、甚至记入个人会计诚信记录，后果由你本人承担。

✅ 优势：几分钟即可刷完约十几小时的学时，无需真实挂机等待。

本脚本已按前端真实节奏分段上报（每 300 秒一次）以降低异常特征，
但无法完全消除被识别的风险。
==============================================================
"""


def new_session():
    s = requests.Session()
    s.headers.update({"User-Agent": UA, "Accept-Language": "zh-CN,zh;q=0.9"})
    return s


# ---------------------------------------------------------------- 登录
def login(idcard=None, name=None):
    idcard = idcard or input("身份证号: ").strip()
    name = name or input("姓名: ").strip()
    s = new_session()
    s.get(MEMBER + "/home/Login2", timeout=25)

    import ddddocr
    ocr = ddddocr.DdddOcr()
    for attempt in range(1, 9):
        cap = s.get(MEMBER + "/home/GetCaptcha", timeout=25)
        text = re.sub(r"[^0-9a-zA-Z]", "", ocr.classification(cap.content))
        print(f"[{attempt}] 验证码识别: {text!r}")
        if len(text) != 4:
            time.sleep(0.4)
            continue
        r = s.post(MEMBER + "/home/Login2", timeout=25, allow_redirects=True,
                   data={"way": "0", "LoginName": idcard, "Password": name,
                         "Captcha": text, "RememberMe": "true"})
        if "/home/login" not in r.url.lower() and "/login2" not in r.url.lower():
            print("登录成功 ->", r.url)
            with open(COOKIE_FILE, "w", encoding="utf-8") as f:
                json.dump(s.cookies.get_dict(), f, ensure_ascii=False)
            print("cookie 已保存:", COOKIE_FILE)
            return s
        print("  登录失败，重试…")
        time.sleep(0.4)
    print("登录多次失败")
    sys.exit(2)


def load_session():
    s = new_session()
    try:
        with open(COOKIE_FILE, encoding="utf-8") as f:
            s.cookies.update(json.load(f))
    except FileNotFoundError:
        print("未找到 cookie，请先执行: python auto_study.py login")
        sys.exit(2)
    return s


# ---------------------------------------------------------------- 解析
def hms_to_sec(hms):
    m = re.match(r"(\d+):(\d+):(\d+)", hms or "")
    if not m:
        return 0
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3))


def get_courses(s, classid):
    """返回 [{courseId, name, progress%}]"""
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
    """返回 [{wareId, title, totalSec, learnedSec, videoUrl}]"""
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
    """从 H5 播放页提取上报所需字段。"""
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


# ---------------------------------------------------------------- 上报（replay 方式）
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


def collect_todo(s, classid, only_course=None):
    """返回 [(course, [courseware...])]，只含未完成课件。"""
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


# ---------------------------------------------------------------- replay 方式
def run_replay(s, classid, only_course, chunk, delay):
    courses, todo = collect_todo(s, classid, only_course)
    print(f"\n班级 {classid} 共 {len(courses)} 门课：")
    for c in courses:
        mark = "[OK]" if c["progress"] >= 100 else "[  ]"
        print(f"  {mark} {c['progress']:6.2f}%  {c['name']}  (courseId={c['courseId']})")
    if not todo:
        print("\n没有未完成课程。")
        return

    total_left = sum(w["totalSec"] - w["learnedSec"] for _, ws in todo for w in ws)
    print(f"\n未完成课件 {sum(len(ws) for _, ws in todo)} 个，合计约 {total_left/3600:.2f} 小时。")

    for c, wares in todo:
        print(f"\n== 课程 {c['courseId']} {c['name']} ({c['progress']}%) ==")
        for w in wares:
            remain = w["totalSec"] - w["learnedSec"]
            print(f"  [..] 课件 {w['wareId']} {w['title']} 剩 {remain}s")
            meta = get_videoh5_meta(s, w["videoUrl"])
            pos = w["learnedSec"]
            left = remain
            while left > 0:
                step = min(chunk, left)
                r = report_time(s, meta, classid, step, pos + step)
                print(f"      上报 {step}s -> HTTP {r.status_code} {r.text[:60]}")
                left -= step
                pos += step
                time.sleep(delay)
        courses2 = get_courses(s, classid)
        c2 = next((x for x in courses2 if x["courseId"] == c["courseId"]), None)
        if c2:
            print(f"  >> 课程 {c['courseId']} 进度更新为 {c2['progress']:.2f}%")
    print("\n完成。可到 /myclass/index 或 /Learning/Index 核对进度。")


# ---------------------------------------------------------------- play 方式（真实播放）
def run_play(s, classid, only_course):
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("真实播放需要 Playwright：")
        print("  pip install playwright && playwright install chromium")
        return

    courses, todo = collect_todo(s, classid, only_course)
    if not todo:
        print("没有未完成课程。")
        return
    total_left = sum(w["totalSec"] - w["learnedSec"] for _, ws in todo for w in ws)
    print(f"\n真实播放：共 {sum(len(ws) for _, ws in todo)} 个课件，"
          f"预计需真实耗时约 {total_left/3600:.2f} 小时。请保持窗口不关闭。")

    with open(COOKIE_FILE, encoding="utf-8") as f:
        cookies = json.load(f)

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False)
        context = browser.new_context(user_agent=UA)
        for name, val in cookies.items():
            context.add_cookies([{
                "name": name.lstrip("."), "value": val,
                "domain": ".training.sdufe.edu.cn", "path": "/",
            }])
        page = context.new_page()

        for c, wares in todo:
            print(f"\n== 播放课程 {c['courseId']} {c['name']} ==")
            for w in wares:
                remain = w["totalSec"] - w["learnedSec"]
                url = w["videoUrl"] if w["videoUrl"].startswith("http") else WWW + w["videoUrl"]
                print(f"  > 课件 {w['wareId']} {w['title']}，等待播放 {remain}s …")
                page.goto(url, wait_until="domcontentloaded", timeout=60000)
                # 静音并确保播放（规避浏览器自动播放限制）
                try:
                    page.wait_for_selector("video", timeout=15000)
                    page.evaluate("(v)=>{v.muted=true; try{v.play()}catch(e){}}",
                                  page.query_selector("video"))
                except Exception:
                    pass
                # 真实等待；期间每 30 秒检查一次，若被暂停则续播
                waited = 0
                while waited < remain:
                    time.sleep(30)
                    waited += 30
                    try:
                        page.evaluate("(v)=>{if(v.paused){v.muted=true;try{v.play()}catch(e){}}}",
                                      page.query_selector("video"))
                    except Exception:
                        pass
                # 关闭页面，触发 beforeunload 上报剩余时长
                page.close()
                page = context.new_page()

        browser.close()
        print("\n播放完成。")


# ---------------------------------------------------------------- 主流程
def run(classid, only_course, dry_run, method, chunk, delay, assume_yes):
    s = load_session()

    if dry_run:
        courses, todo = collect_todo(s, classid, only_course)
        print(f"班级 {classid} 共 {len(courses)} 门课：")
        for c in courses:
            mark = "[OK]" if c["progress"] >= 100 else "[  ]"
            print(f"  {mark} {c['progress']:6.2f}%  {c['name']}  (courseId={c['courseId']})")
        for c, wares in todo:
            print(f"\n== 课程 {c['courseId']} {c['name']} ({c['progress']}%) ==")
            for w in wares:
                remain = w["totalSec"] - w["learnedSec"]
                print(f"  [..] 课件 {w['wareId']} {w['title']} 剩 {remain}s")
        return

    if method not in ("replay", "play"):
        print("请选择刷课方式：")
        print("  1) replay —— 直接回放上报接口（快，几分钟；有作废/诚信风险）")
        print("  2) play   —— 真实播放（稳，耗时=课程时长）")
        method = "replay" if input("输入 1/2（默认 1）: ").strip() or "1" == "1" else "play"
        method = "play" if (input and False) else method

    if method == "replay":
        print(WARN_REPLAY)
        if not assume_yes:
            ok = input("输入 yes 确认继续，其它任意键退出: ").strip().lower()
            if ok not in ("yes", "y"):
                print("已取消。")
                return
        run_replay(s, classid, only_course, chunk, delay)
    else:
        run_play(s, classid, only_course)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["login", "run"])
    ap.add_argument("classid", nargs="?", default="6544")
    ap.add_argument("--course", help="只处理某门课 courseId")
    ap.add_argument("--dry-run", action="store_true", help="只列出，不上报/不播放")
    ap.add_argument("--method", choices=["replay", "play"], help="刷课方式")
    ap.add_argument("--chunk", type=int, default=300, help="replay 每次上报秒数")
    ap.add_argument("--delay", type=float, default=0.2, help="replay 两次上报间隔秒")
    ap.add_argument("--yes", action="store_true", help="replay 跳过二次确认")
    args = ap.parse_args()

    if args.cmd == "login":
        login()
    else:
        run(args.classid, args.course, args.dry_run, args.method,
            args.chunk, args.delay, args.yes)
