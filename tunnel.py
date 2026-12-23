"""通过 Cloudflare 隧道把本地服务开到公网。

用免费版的「快速隧道」：不需要账号、不需要域名，
双击 tunnel.bat 就会拿到一个 https://xxx.trycloudflare.com 的地址。

想固定地址、长期使用，见 README 里的「命名隧道」一节。
"""
from __future__ import annotations

import msvcrt
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
CLOUDFLARED = BASE_DIR / "bin" / "cloudflared.exe"
LOCAL_URL = "http://127.0.0.1:8000"
URL_RE = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")
URL_FILE = BASE_DIR / "data" / "tunnel.txt"
LIVE_FILE = BASE_DIR / "live.txt"
LOG_FILE = BASE_DIR / "tunnel.log"
CONSOLE_LOG = BASE_DIR / "data" / "tunnel_console.log"
LOCK_FILE = BASE_DIR / "data" / "tunnel.lock"

_lock_handle = None


def log(msg: str) -> None:
    """往控制台和日志文件各写一份。

    计划任务启动时没有控制台，光 print 谁也看不见，出问题没地方查。
    """
    stamp = time.strftime("%Y-%m-%d %H:%M:%S")
    print(msg)
    try:
        with CONSOLE_LOG.open("a", encoding="utf-8") as fh:
            fh.write(f"[{stamp}] {msg}\n")
    except OSError:
        pass


def claim_lock():
    """只让一个隧道进程在跑。

    计划任务和手动双击有可能同时起两个，两个实例会互相抢着写地址文件，
    页面上显示的地址和实际连上的对不上。用文件锁挡住第二个。
    """
    global _lock_handle
    LOCK_FILE.parent.mkdir(parents=True, exist_ok=True)
    fh = open(LOCK_FILE, "a+b")
    try:
        msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        fh.close()
        return False
    _lock_handle = fh
    return True


def clear_url_file() -> None:
    """隧道断了就把地址文件清空，别让页面上留着一个打不开的地址。"""
    try:
        if URL_FILE.exists():
            URL_FILE.unlink()
    except OSError:
        pass


def publish_live_url(url: str) -> None:
    """把当前公网地址写进仓库里的 live.txt 并推上去。

    GitHub Pages 上的入口按钮读的就是这个文件——隧道每次重连地址都会变，
    不同步的话按钮就指向一个已经失效的地址了。
    推不上去也不影响隧道本身，隧道照常用。
    """
    try:
        LIVE_FILE.write_text(url + "\n", encoding="utf-8")
    except OSError as exc:
        log(f"写 live.txt 失败：{exc}")
        return

    if not (BASE_DIR / ".git").is_dir():
        return

    for attempt in range(3):
        try:
            subprocess.run(
                ["git", "add", "live.txt"], cwd=BASE_DIR, capture_output=True, timeout=30
            )
            # 只提交 live.txt，别把用户别的改动一起带上去
            commit = subprocess.run(
                ["git", "commit", "-q", "-m", "live: 更新公网地址", "--", "live.txt"],
                cwd=BASE_DIR, capture_output=True, text=True, timeout=30,
            )
            if commit.returncode != 0:
                # 没改动就不用提交了
                return
            push = subprocess.run(
                ["git", "push", "-q", "origin", "main"],
                cwd=BASE_DIR, capture_output=True, text=True, timeout=120,
            )
            if push.returncode == 0:
                log(f"入口地址已同步到 GitHub：{url}")
                return
            log(f"推送 live.txt 失败（第 {attempt + 1} 次）：{push.stderr.strip()[:160]}")
        except (OSError, subprocess.SubprocessError) as exc:
            log(f"推送 live.txt 出错（第 {attempt + 1} 次）：{exc}")
        time.sleep(10)


def local_server_up() -> bool:
    try:
        with urllib.request.urlopen(f"{LOCAL_URL}/api/health", timeout=3) as resp:
            return resp.status == 200
    except (urllib.error.URLError, OSError):
        return False


def wait_for_server(timeout: float = 180.0) -> bool:
    """等服务起来。开机自启时服务器可能比隧道慢一点，先等等再说。"""
    deadline = time.time() + timeout
    while time.time() < deadline:
        if local_server_up():
            return True
        time.sleep(2)
    return False


def main() -> int:
    if not CLOUDFLARED.exists():
        log("找不到 bin\\cloudflared.exe，请重新下载后放到 bin 目录。")
        return 1

    if not claim_lock():
        log("已经有一个隧道在跑了，地址见 data\\tunnel.txt。")
        return 0

    if not wait_for_server():
        log(f"本地服务没在 {LOCAL_URL} 上跑。")
        log("先双击 start.bat 把服务起起来，再运行 tunnel.bat。")
        return 1

    log("正在建立 Cloudflare 隧道，等一会儿会给出公网地址…")
    log("-" * 60)

    announced = False
    last_url = ""
    fail_streak = 0
    while True:
        proc = subprocess.Popen(
            [
                str(CLOUDFLARED),
                "tunnel",
                "--url",
                LOCAL_URL,
                "--no-autoupdate",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )

        assert proc.stdout is not None
        with LOG_FILE.open("a", encoding="utf-8") as fh:
            for line in proc.stdout:
                line = line.rstrip()
                if not line:
                    continue
                fh.write(line + "\n")
                fh.flush()
                print(line)

                match = URL_RE.search(line)
                if match:
                    url = match.group(0)
                    # 每次重连都是新地址，文件里得跟着更新，
                    # 不然页面上显示的还是已经失效的那个
                    URL_FILE.write_text(url + "\n", encoding="utf-8")
                    if url != last_url:
                        last_url = url
                        fail_streak = 0
                        log(f"公网地址：{url}")
                        publish_live_url(url)
                    if not announced:
                        announced = True
                        log("-" * 60)
                        log(f"口令文件：data\\access.txt（没设口令的话谁都能进来）")
                        log("-" * 60)
                        try:
                            webbrowser.open(url)
                        except Exception:
                            pass

        code = proc.wait()
        # 隧道断了，之前写进文件的地址就作废了。
        # 不清掉的话，页面上会一直显示一个打不开的地址，还会被人复制发出去。
        clear_url_file()
        # 连续失败要退避：申请快速隧道有频率限制，死命重连只会一直吃 429，
        # 越拖越久。连上过一次就说明状态正常，退回 3 秒。
        fail_streak += 1
        wait = min(3 * (2 ** min(fail_streak - 1, 6)), 300)
        log(f"隧道进程退出了（{code}），{wait} 秒后重连…")
        time.sleep(wait)


if __name__ == "__main__":
    sys.exit(main())
