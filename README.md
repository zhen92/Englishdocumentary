# 纪录片听写练习

给英美纪录片课做的本地练习工具：上传片子自动转字幕，然后按课堂的挖空听写方式练。

## 启动

双击 `start.bat`，浏览器打开 http://127.0.0.1:8000

- `start.bat`：普通启动。端口已经在监听时不会重复开服务，只会帮你打开浏览器。
- `serve.bat`：后台跑，进程挂了 3 秒后自动拉起，日志写到 `server.log`。

上传的片子、字幕、练习记录都存在 `data/docdict.db`，视频原文件在 `media/`，
这些都不会因为刷新页面或重启服务而丢失。刷新页面时会自动回到上次看的那部片子。

改了前端代码以后，如果页面看着还是旧的，按 Ctrl+F5 强刷一次。

## 从 GitHub 克隆下来怎么跑

仓库里只有源码：`.venv/`、`data/`、`media/`、`subtitles/`、`exports/`、`bin/`
都不在版本控制里，克隆下来是空的，要自己装一遍：

```bash
# 1. 建虚拟环境（Python 3.12，别用 3.13）
uv venv --python 3.12 .venv
# 或者：py -3.12 -m venv .venv

# 2. 装依赖（清华源）
uv pip install --python .venv/Scripts/python.exe --index-url https://pypi.tuna.tsinghua.edu.cn/simple -r requirements.txt
# 或者：.venv\Scripts\python.exe -m pip install -r requirements.txt
```

装完双击 `start.bat` 就行。`data/`、`media/`、`subtitles/`、`exports/` 启动时自动建，不用手动建。

要开公网隧道的话，还得把 `cloudflared.exe` 放进 `bin\`（bin 目录是空的，
exe 太大没进仓库），然后跑一次 `install-autostart.ps1`。
两个 `.vbs` 都按脚本自己所在目录定位，克隆到哪个路径都能用。

## 发到 GitHub

先在 github.com 上新建一个**空的**仓库（建的时候别勾 README / .gitignore / LICENSE），
然后双击 `publish-github.bat`，按提示填 GitHub 用户名、邮箱、仓库名，
它会自动配好提交身份、提交并推送。

推送上去的是源码。数据库、字幕、视频原片、口令文件、密钥、Python 环境、
cloudflared.exe 和日志都被 `.gitignore` 挡着，不会外泄。

## 界面

便当盒布局：视频占左侧大格，字幕列表在视频右边，两者等高（字幕多时内部滚动）；
片长、字幕句、词数、空镜时长排成一行小卡片，放在视频下方；练习区在最下面整行展开。
复古配色（深褐底 + 琥珀色 + 硬边偏移阴影），数字用等宽字体。

顶栏右边是**换片按钮**，点开列出所有片子（标题、时长、上传时间、状态），点一条就切过去。
列表底部有一行**公网地址**，点「复制」直接把这个页面的公网链接复制下来发给同学。

字幕列表上方有**搜索框**，输入关键词实时过滤，命中的词会高亮，右边显示命中条数。

等待转写时播放器上方会出现进度条，实时显示识别进度百分比，完成后自动收起。

播放器工具条上有「字幕大小」滑块和 A-／A+ 按钮，60%～200% 之间调。
视频上的字幕、右侧字幕列表、挖空练习文字会一起放大缩小，设好的尺寸记在浏览器本地（localStorage），刷新还在。

## 三种练习模式

| 模式 | 做什么 |
| --- | --- |
| **字幕挖空听写** | 字幕里的实词被挖空，听音频填空，提交后逐个标出对/错/漏。点空格可以只重听那个词 |
| **点字幕定位** | 右侧字幕列表点任意一句跳到对应位置，鼠标划过可预览时间点。点一下会播放这一句，播完自动停在这一句末尾；再点一次可以重听 |
| **盲听听写** | 不看字幕，听写整段，提交后逐词比对，标出漏写、写错、多余 |
| **生词本** | 挖空练习里写错和漏写的词自动收进来，带原句和时间点。可以重听、标「会了」、复制或导出成 txt 带去背 |

播放控制：点字幕、点「上一句/下一句」都是**播一句就停**，停在最后一句的末尾。
想连续听下去就按播放器上的 ▶，它是自由播放，不会自己停。

## 播放控制

| 控件 | 作用 |
| --- | --- |
| **进度条** | 视频正下方的一条，拖动可以跳到任意位置。橙色是已播，灰色是已经缓冲下来的部分；鼠标划过会显示那个点的时间 |
| **播放速度** | 0.5× 到 1.5×，听不清就放慢 |
| **循环本句** | 打开后点任意一句，它会一直重复播，练难句用 |
| **空格** | 播放 / 暂停 |
| **← →** | 上一句 / 下一句 |
| **回车** | 挖空模式下跳到下一个空，并把那个词重播一遍 |

空格在按钮上时按按钮自己的意思走（比如聚焦「导出」时不会误触发播放）。

缓冲不够时视频右上角会冒出「缓冲中…」，公网隧道上传不快的时候别以为播放器卡死了。

### 页面卡顿是怎么解决的

之前播放时每秒会重写好几次字幕浮层的 DOM、还会把整张字幕表重新扫一遍，
片子一长就明显发涩。现在：

- 浮层内容没变就不碰 DOM（实测播 3 秒只重画 1 次，之前是 12 次）
- 高亮只动当前和上一条，不再每次遍历全部字幕
- 搜索框延迟 160ms 再重画列表，连着打字不卡
- 拖进度条时只移动画面，松手才真的跳转（每移动一格发一次 Range 请求，公网上根本没法用）

## 生词本

挖空练习提交后自动维护：写错或漏写的词连同原句、时间点收进来；下次练到同一句答对了，
这个词会自动标成「已掌握」。勾上「显示已掌握」可以回看已经解决的词。

数据存在 `data/docdict.db` 的 `wordbook` 表，跟着片子走，换片子就是另一份。

## 上传去重

上传时会算一遍文件内容的指纹。传过同一部片子就直接复用之前转写好的字幕，
不会在 `media/` 里再存一份，也不会重新转写一遍。片库里现有的片子上传时右上角会提示。

上传本身是**分片**传的：一次只发 16MB，传完再合并。这样从公网传几个 G 的原片也不会被卡住。

## 删除片子

两个地方能删：

- 顶栏换片列表里，每部片子右边有个「删除」按钮
- 播放器工具条上的「删除这部」，删的是当前正在看的那部

删之前会弹确认框，写着这部片子有多大。删掉的东西：

- `media/` 里的原片
- 手机可播版（如果转过）
- 导出的剪空镜版
- 字幕、空镜列表、生词本

正在转写或转码的片子也能删：后台任务会停下来，文件如果正被占用会等释放后自动清掉。

删了就是真没了，没有回收站，删之前想清楚。

## 访问口令

给服务器设一个口令，所有接口都要口令才能进。两种给法，任选一种：

- 把口令写进 `data/access.txt`（一行，纯文本）——推荐，重启也在
- 设环境变量 `DOCDICT_PASSWORD`——临时开门用，优先级更高

没设口令时门是全开的，本地自己用不用管这件事。
一旦开到公网，**必须**设口令，否则谁都能往里上传片子，把硬盘塞满。

口令输错会留在登录页上，输对之后记住 30 天，右上角有「登出」。

## 公网访问（Cloudflare 隧道）

用 Cloudflare 的免费隧道，不用买服务器、不用备案、不用端口映射：

1. 先双击 `start.bat` 把本地服务跑起来
2. 双击 `tunnel.bat`，窗口里会打印出一个 `https://xxx.trycloudflare.com` 的地址
   （同时会自动打开浏览器，地址也写到 `data/tunnel.txt`）
3. 把这个地址发给同学，他们就能用了

注意事项：

- **别关窗口**：窗口关了隧道就断。电脑关机、断网也一样断。
  （用下面的计划任务启动就没有窗口，隧道自己跑着，地址记在 `data\tunnel.txt`，
  日志在 `data\tunnel_console.log`）
- **地址每次重启都会变**：快速隧道不认账号，地址是临时的。
  想固定地址就用下面的「命名隧道」。
- **现在地址也能在页面上看**：点顶栏的换片按钮，列表最下面有一行「公网地址」，
  右边「复制」按钮一键复制。隧道重连换了新地址，刷新一下就能看到。
- **有些网络解不了 trycloudflare 域名**：学校 DNS 有时会直接回「域名不存在」。
  Chrome 里打开 `chrome://settings/security` → 打开「安全 DNS」就能绕过去；
  实在不行就把系统的 DNS 换成 223.5.5.5 或 114.114.114.114。
- **转写还是在这台电脑上跑**：同学传片子会上传到你这台电脑，
  Whisper 在本机 CPU 上慢慢转（45 分钟的片子约 10 分钟），转完他们就能练了。
- **上传速度看你的宽带**：实测走隧道 120MB 约 23 秒（5.5MB/s），
  3GB 的原片要传十几分钟。急的话先在本机上传，再把地址发出去。
- **密码要设**：见上一节。

### 开机自动运行（推荐）

不用每次手动双击。运行一次 `install-autostart.ps1`（右键「使用 PowerShell 运行」），
会注册两个 Windows 计划任务：

| 任务 | 干什么 |
| --- | --- |
| `docdict-server` | 开机登录后自动起本地服务 |
| `docdict-tunnel` | 开机登录后自动起公网隧道 |

这两个任务由 Windows 自己拉起，**而且是隐藏窗口跑的**——任务动作走
`wscript.exe` + `docdict-server.vbs` / `docdict-tunnel.vbs`，不会弹出任何
Python 或命令行窗口（直接跑 `.bat` / `python.exe` 是会弹窗的，任务每次自愈
重连就弹一次，非常烦）。

所以关掉 Qoder、重启电脑之后服务都还在，也不会打扰你；
而且这两个任务是**自愈**的：万一进程被谁误杀了（关终端、注销、某些清理工具
会连带把会话里的进程一起带走），任务会在 1～2 分钟内自己爬起来，
不用手动重开。具体是三层保险：

| 保险 | 作用 |
| --- | --- |
| 每分钟重复触发 | 任务不在跑就重新拉起，跑着就忽略 |
| 失败自动重启 | 任务非正常退出，1 分钟后重启 |
| 不限时长 + 允许电池供电 | 笔记本拔电源不会被停掉，默认 72 小时上限也会被去掉 |

看任务状态和日志：

```powershell
Get-ScheduledTask -TaskName 'docdict-*' | Select-Object TaskName, State
Get-Content data\tunnel_console.log -Tail 20   # 隧道每次连上/重连的记录
```

想手动重来一遍：

```powershell
Stop-ScheduledTask -TaskName docdict-server   # 先停
Start-ScheduledTask -TaskName docdict-server   # 再起
```

不想让它老在后台待着（本地自己用就够了）就把它禁用掉，
禁用之后不会再被任何触发器拉起来：

```powershell
Disable-ScheduledTask -TaskName 'docdict-server'
Disable-ScheduledTask -TaskName 'docdict-tunnel'
```

想再开回来：`Enable-ScheduledTask -TaskName 'docdict-*'` 之后
`Start-ScheduledTask`，或者干脆重跑一次 `install-autostart.ps1`。

隧道地址还是每次重启都会变。嫌烦的话就用命名隧道。

### 命名隧道（固定地址，需要自己的域名）

想让地址一直是 `https://docdict.你的域名.com`，需要一个托管在 Cloudflare 的域名，
然后在项目目录里依次执行：

```bash
bin\cloudflared.exe tunnel login          # 浏览器里登录 Cloudflare，授权一次
bin\cloudflared.exe tunnel create docdict # 创建隧道，记住输出的 Tunnel ID
```

Cloudflare 后台 → Zero Trust → Networks → Tunnels 里给这个隧道加一条 Public Hostname：
子域 `docdict`、域名你的域名、类型 HTTP、URL `http://127.0.0.1:8000`。
之后每次启动隧道用：

```bash
bin\cloudflared.exe tunnel run docdict
```

## 空镜处理

纪录片里的空镜（风景、环境镜头）基本都对应旁白中断，所以这里用**语音活动间隙**来识别，
不检测画面。识别出的无语音段会在字幕列表里用斜体标出，可以：

- 勾选「跳过空镜」，播放时自动越过
- 点「导出剪空镜版」，生成一份剪掉空镜的新视频

阈值在 `backend/app/config.py` 的 `SILENCE_GAP_SEC`（默认 1.5 秒）。

## 字幕来源

- **自动转写**：Whisper `small` 模型，CPU 上约 4.2 倍实时，45 分钟的片子约 10 分钟转完
- **自己上传**：SRT 或 VTT，会覆盖自动转写的结果（片子里有人名地名时推荐用这个）

自动转写的模型可以在 `config.py` 里改 `WHISPER_MODEL`，可选 `tiny` / `base` / `small` / `medium`。

## 手机可播版

原片常常是 HEVC（H.265）编码，手机浏览器和微信里放不出来，PC 上能播但同学用手机打开就是黑屏或者转圈。
播放器工具条上有个「手机可播版」按钮，点一下，后台把片子转成 H.264 + 720p 的小文件：

- 按钮变成进度百分比，转完自动切成手机版继续播（位置不变），原片还在，不会被覆盖
- 大运河那部 3.06GB 的原片，转出来 133MB（1280x720，H.264 High，1.46Mbps）
- 12 分钟的片子在 CPU 上大约要 6～8 分钟，比转字幕还慢，所以做成手动点按钮，不自动跑
- 原片本来就是 H.264 且不超过 720p 的话直接复用原文件，不重转

参数在 `backend/app/main.py` 里：`WEB_HEIGHT`（默认 720）、`WEB_VIDEO_BITRATE`（1800k）、`WEB_AUDIO_BITRATE`（128k）。

## 目录

```
docdict/
├── backend/app/
│   ├── config.py      路径、ffmpeg 定位、模型设置
│   ├── store.py       SQLite 存储
│   ├── transcribe.py  转写、空镜检测、SRT 读写
│   ├── practice.py    出题与判分
│   ├── auth.py        访问口令与会话签名
│   ├── main.py        API 路由
│   └── static/        前端页面
├── media/             上传的视频
├── exports/           导出的剪空镜视频
├── data/              数据库、口令文件、密钥
├── tools/             数据库取证脚本（本地保留，不在仓库里）
├── bin/               cloudflared.exe（公网隧道用）
├── tunnel.bat         一键开公网隧道
├── install-autostart.ps1  注册开机自启的计划任务
├── start.bat
└── serve.bat
```

## 环境说明

都装好了，直接 `start.bat` 就行。几个踩过的坑，改环境时注意：

- **Python 3.12**（不是 3.13），用 uv 建的 `.venv`
- **av 必须 <14**：新版移除了 `metadata_errors` 参数，会让 faster-whisper 的 `decode_audio` 报 TypeError
- **ffmpeg 从 pip 装**：`imageio-ffmpeg` 自带可执行文件，不需要系统级安装
- **视频必须流式返回**：整个文件读进内存再响应的话，浏览器要等好几秒才拿到响应头，
  解码器等不及就卡住不播了。现在按 1MB 一块往外推，`/api/documents/{id}/media` 走的是 `StreamingResponse`
- **Range 响应的长度要对上**：客户端要 `bytes=100-200` 就只能回 101 个字节，
  多回一个 uvicorn 就抛 "Response content longer than Content-Length"，
  公网上 Cloudflare 会直接报 520，拖进度条就废了
- **批处理文件要 UTF-8 带 BOM + CRLF**：cmd.exe 解析 .bat 时编码或换行不对，整段命令都会被拆错；
  延时用 `ping -n 4 127.0.0.1 >nul`，不要用 `timeout`（没有控制台时会失败）
- **HuggingFace 走镜像**：`config.py` 里设了 `HF_ENDPOINT=https://hf-mirror.com`，直连会超时
- **PyPI 用清华镜像**：默认源太慢，装依赖时加 `--index-url https://pypi.tuna.tsinghua.edu.cn/simple`

重新装依赖：

```bash
uv pip install --python .venv/Scripts/python.exe --index-url https://pypi.tuna.tsinghua.edu.cn/simple -r requirements.txt
```
