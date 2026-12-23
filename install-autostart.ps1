# 把本地服务和公网隧道注册成开机自启的计划任务。
#
# 计划任务由 Windows 自己的服务拉起，不挂在任何终端窗口下面，
# 所以关掉 Qoder、重启电脑之后服务都还在，不会莫名其妙打不开。
#
# 除了开机自启，还额外加了三层保险（之前就是因为会话被中断、进程被一起杀掉，
# 任务没有再被拉起来，网站就彻底打不开了）：
#   1. 每分钟重复触发一次：任务不在跑就重新拉起，跑着就忽略
#   2. 失败自动重启：任务非正常退出，1 分钟后重启
#   3. 不限运行时长、允许电池供电时运行：笔记本拔电源不会被停掉
#
# 用法：右键这个文件 →「使用 PowerShell 运行」，或者在终端里执行：
#   powershell -ExecutionPolicy Bypass -File install-autostart.ps1

$ErrorActionPreference = 'Stop'
$dir = Split-Path -Parent $MyInvocation.MyCommand.Path
$user = "$env:USERDOMAIN\$env:USERNAME"

function Register-DocTask($name, $exe, $argLine, $desc) {
    if ([string]::IsNullOrEmpty($argLine)) {
        $action = New-ScheduledTaskAction -Execute $exe -WorkingDirectory $dir
    } else {
        $action = New-ScheduledTaskAction -Execute $exe -Argument $argLine -WorkingDirectory $dir
    }

    # 触发器一：登录时启动一次
    $atLogon = New-ScheduledTaskTrigger -AtLogOn -User $user
    # 触发器二：每分钟检查一次，任务掉线就重新拉起
    $everyMin = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) `
        -RepetitionInterval (New-TimeSpan -Minutes 1) `
        -RepetitionDuration (New-TimeSpan -Days 3650)

    $principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited

    $settings = New-ScheduledTaskSettingsSet `
        -MultipleInstances IgnoreNew `
        -AllowStartIfOnBatteries `
        -DontStopIfGoingOnBatteries `
        -StartWhenAvailable `
        -RestartCount 999 `
        -RestartInterval (New-TimeSpan -Minutes 1) `
        -ExecutionTimeLimit ([TimeSpan]::Zero)

    Register-ScheduledTask -TaskName $name -Action $action -Trigger @($atLogon, $everyMin) `
        -Principal $principal -Settings $settings -Description $desc -Force | Out-Null
    Write-Host "已注册任务：$name"
}

# 服务走 serve.bat，崩了它自己会拉起来；
# 隧道直接跑 tunnel.py，别走 tunnel.bat——那个结尾有 pause，卡住就没法自动重连了
#
# 两个任务的动作都走 wscript + .vbs 隐藏启动：
# 直接跑 .bat / python.exe 会弹出控制台窗口，任务每次自愈重连就弹一次，很烦。
$wscript = Join-Path $env:SystemRoot 'System32\wscript.exe'
Register-DocTask 'docdict-server' $wscript 'docdict-server.vbs' '纪录片听写练习：本地服务（隐藏窗口）'
Register-DocTask 'docdict-tunnel' $wscript 'docdict-tunnel.vbs' '纪录片听写练习：公网隧道（隐藏窗口）'

# 注册完确保任务是启用状态（Disable-ScheduledTask 过的话这里会打开）
Enable-ScheduledTask -TaskName 'docdict-server' | Out-Null
Enable-ScheduledTask -TaskName 'docdict-tunnel' | Out-Null

# 立刻起一个正在跑的实例：先起服务，等它真的通了再起隧道
Start-ScheduledTask -TaskName 'docdict-server'
$up = $false
for ($i = 0; $i -lt 30; $i++) {
    Start-Sleep -Seconds 2
    try {
        $r = Invoke-WebRequest -Uri 'http://127.0.0.1:8000/api/health' -TimeoutSec 3 -UseBasicParsing
        if ($r.StatusCode -eq 200) { $up = $true; break }
    } catch { }
}

if ($up) {
    Start-ScheduledTask -TaskName 'docdict-tunnel'
    Write-Host '服务已就绪，隧道已启动。'
} else {
    Write-Host '服务没起来，隧道先没起。手动双击 start.bat 看看报什么错。'
}

Write-Host ''
Write-Host '搞定。服务会在每次开机登录后自动起来。'
Write-Host '万一进程被意外杀掉，计划任务会在 1 分钟内把它拉起来。'
Write-Host '当前公网地址在 data\tunnel.txt 里，页面顶栏的换片列表底部也能看到。'
Write-Host '隧道断了会自动重连，但地址会变。用命名隧道才能固定地址。'
