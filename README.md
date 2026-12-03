# 山财培训网（青岛）继续教育助手

> 山财培训网青岛平台（`qingdao.training.sdufe.edu.cn`）会计继续教育课程的自动化学习辅助工具。
> 图形界面 + 命令行双形态：自动登录（OCR 验证码识别）、枚举培训班/课程/课件、按需播放或上报学习进度。

---

## ⚠️ 免责声明（请先阅读）

1. **本项目仅供个人学习、研究 Python 网络编程与自动化技术之用**，作者不对任何使用后果负责。
2. 本平台服务对象为**会计人员继续教育**，学时由青岛市财政局监管，并会自动同步到
   「全国会计人员统一服务管理平台」（财政部系统）。**伪造、刷满学时会涉及个人诚信与职业记录问题**，
   平台用户协议亦禁止脚本刷课。
3. 平台可能**回查并作废异常学时、封禁账号**；WAF 存在行为风控，持续高频异常请求会被标记。
   由此产生的一切后果（学时作废、诚信记录影响、账号处罚等）**由使用者本人承担**。
4. 请优先使用「**真实播放**」模式（让视频真实播完，自己同时做别的事），
   「**快速刷课**」模式会跳过真实播放直接把时长写入记录，**风险显著更高**，请自行评估是否使用。
5. 如你是平台方并认为本项目不妥，请通过 Issue 联系，作者会配合处理。

---

## 功能

| 功能 | 说明 |
|------|------|
| 登录 | 身份证号 + 姓名，4 位图形验证码由 `ddddocr` 自动识别，失败自动重试（最多 8 次）；登录态可缓存复用 |
| 培训班枚举 | 读取 `/myclass/index`，下拉选择培训班 |
| 课程/课件解析 | 解析每门课的听课进度、每个课件的总时长/已学时长/H5 播放地址 |
| 真实播放（play） | 用 Playwright 驱动本机 Edge/Chrome 真实打开 H5 播放页并播完，静音、被暂停自动续播；风险最低 |
| 快速刷课（replay） | 直接调用学习时长上报接口（`/home/SetTimePcH5`），按前端节奏分段上报，几分钟刷完十几小时；风险较高 |
| 图形界面 | `customtkinter` 深色界面：登录区、培训班选择、方式切换、风险确认、实时日志、随时停止 |
| 命令行 | `auto_study.py` 提供 login / run 子命令，支持 `--dry-run` 只预览不执行 |

---

## 快速开始

### 1. 安装依赖

```bash
python -m venv .venv
.venv\Scripts\activate          # Windows
pip install -r requirements.txt
```

真实播放模式还需要 Playwright 的浏览器驱动：

```bash
playwright install chromium
```

> 若系统已安装 Microsoft Edge 或 Google Chrome，`core.py` 会优先复用系统浏览器，无需下载 Chromium。

### 2. 图形界面（推荐）

```bash
python gui.py
```

操作顺序：填身份证号 + 姓名 → 点「登录」→ 选培训班 → 选方式（默认「真实播放」）
→ 点「开始」→ 看下方日志，可随时「停止」。

选择「快速刷课」时必须先勾选「我已了解风险并同意」。

### 3. 命令行

```bash
python auto_study.py login                          # 登录并缓存 Cookie
python auto_study.py run 6544 --dry-run             # 只看要学什么，不上报
python auto_study.py run 6544                       # 交互选择方式后执行
python auto_study.py run 6544 --method play         # 真实播放
python auto_study.py run 6544 --method replay --yes # 快速刷课（跳过二次确认）
python auto_study.py run 6544 --course 531          # 只处理某门课
```

常用参数：

| 参数 | 默认 | 说明 |
|------|------|------|
| `--chunk` | `300` | replay 每次上报的秒数（对齐前端 300 秒节奏） |
| `--delay` | `0.2` | replay 两次上报的间隔秒数 |
| `--dry-run` | - | 只枚举，不播放/不上报 |
| `--yes` | - | replay 跳过 `yes` 二次确认 |

### 4. 打包成 exe（可选）

```bash
pip install pyinstaller
pyinstaller SdufeAssistant.spec
```

产物在 `dist/SdufeAssistant/`，整个文件夹一起分发（`SdufeAssistant.exe` 必须与 `_internal` 同目录）。
`dist/` 已加入 `.gitignore`，不会提交到仓库。

---

## 目录结构

```
.
├── core.py              # 核心逻辑：登录、枚举、上报、打开播放页（GUI 与 CLI 共用）
├── gui.py               # customtkinter 图形界面
├── auto_study.py        # 命令行版本（独立实现，便于脚本化/调试）
├── SdufeAssistant.spec  # PyInstaller 打包配置
├── requirements.txt     # 依赖清单
├── 方案分析.md           # 平台反自动化机制分析与实现方案（逆向过程记录）
└── .gitignore
```

登录态保存在 `%APPDATA%\SdufeAssistant\session_cookies.json`（非仓库目录），**该文件含真实登录凭证，切勿提交或分享**，已列入 `.gitignore`。

---

## 实现要点

- **登录**：`POST member.training.sdufe.edu.cn/home/Login2`，字段 `way/LoginName/Password/Captcha`，验证码图片来自 `GET /home/GetCaptcha`，与 ASP.NET Session 绑定，因此必须同会话取图 → 识别 → 提交。
- **学习链路**：`member /myclass/index` → `qingdao /Learning/Index/{classId}`（课程与进度）→ `/Learning/OnLineListen/{classId}?courseId=C`（课件与时长）→ `www /Course/VideoH5/{classId}?cId=C&wId=W`（H5 播放页）。
- **时长上报**：H5 页 JS 每秒累加已学秒数，每 300 秒（或暂停/关闭页面）`POST service.training.sdufe.edu.cn/home/SetTimePcH5`，字段 `userid / classid / courseid(GUID) / deltatime / videopos / wareid`。replay 模式按同一节奏分段调用该接口。
- **登录态复用**：`.sctrainingauth` 凭证 Cookie 作用域为根域 `.training.sdufe.edu.cn`，对各子站有效；注入真实浏览器后可免登录打开播放页。

更多逆向细节见 [方案分析.md](方案分析.md)。

---

## License

未指定开源许可证。转载、分发前请先联系作者。
