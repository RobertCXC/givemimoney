[CmdletBinding()]
param(
    [switch]$Dev,
    [switch]$Build,
    [string]$BindHost = "127.0.0.1",
    [int]$Port = 8000,
    [switch]$Lan,
    [switch]$Help,
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$ExtraArgs
)

$ErrorActionPreference = "Stop"

try {
    $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
    [Console]::InputEncoding = $utf8NoBom
    [Console]::OutputEncoding = $utf8NoBom
    $OutputEncoding = $utf8NoBom
} catch {
}

$RootDir = $PSScriptRoot
$FrontendDir = Join-Path $RootDir "frontend"
$DistDir = Join-Path $FrontendDir "dist"

function Show-Usage {
    @"
GiveMiMoney Windows 启动脚本

用法:
  .\start.ps1 [选项]
  start.bat [选项]

选项:
  -Dev, --dev          开发模式：同时启动 FastAPI 后端 (:8000) 与 Vite 前端 (:5173)
  -Build, --build      强制重新构建 frontend\dist 后启动一体化服务
  -Lan, --lan          监听 0.0.0.0（允许局域网访问，默认仅监听 127.0.0.1）
  -BindHost, --host    指定监听地址（默认 127.0.0.1）
  -Port, --port        指定后端端口（默认 8000）
  -Help, --help, -h    显示本帮助信息
"@
}

function Test-LaunchedByExplorer {
    try {
        $current = Get-CimInstance Win32_Process -Filter "ProcessId = $PID" -ErrorAction Stop
        if (-not $current -or -not $current.ParentProcessId) {
            return $false
        }
        $parent = Get-CimInstance Win32_Process -Filter "ProcessId = $($current.ParentProcessId)" -ErrorAction Stop
        if (-not $parent) {
            return $false
        }
        if ($parent.Name -ieq "explorer.exe") {
            return $true
        }
        if ($parent.Name -ieq "cmd.exe" -and $parent.CommandLine -match "(^|\s)/c(\s|$)" -and $parent.ParentProcessId) {
            $grandParent = Get-CimInstance Win32_Process -Filter "ProcessId = $($parent.ParentProcessId)" -ErrorAction Stop
            return ($null -ne $grandParent -and $grandParent.Name -ieq "explorer.exe")
        }
    } catch {
    }
    return $false
}

function Resolve-PythonCommand {
    param([string]$ProjectRoot)

    $venvCandidates = @(
        (Join-Path $ProjectRoot ".venv\Scripts\python.exe"),
        (Join-Path $ProjectRoot "venv\Scripts\python.exe")
    )
    if ($env:VIRTUAL_ENV) {
        $venvCandidates += (Join-Path $env:VIRTUAL_ENV "Scripts\python.exe")
    }

    foreach ($candidate in $venvCandidates) {
        if (Test-Path -LiteralPath $candidate) {
            return @{ FilePath = $candidate; PrefixArgs = @() }
        }
    }

    foreach ($cmdName in @("python.exe", "python3.exe")) {
        $cmds = Get-Command $cmdName -All -ErrorAction SilentlyContinue
        foreach ($cmd in $cmds) {
            if ($cmd.Source -and ($cmd.Source -notlike "*\Microsoft\WindowsApps\*")) {
                return @{ FilePath = $cmd.Source; PrefixArgs = @() }
            }
        }
    }

    $pyCmd = Get-Command py.exe -ErrorAction SilentlyContinue
    if ($pyCmd) {
        & $pyCmd.Source -3 -c "import sys" *> $null
        if ($LASTEXITCODE -eq 0) {
            return @{ FilePath = $pyCmd.Source; PrefixArgs = @("-3") }
        }
    }

    throw "未找到可用的 Python 3 解释器。请先安装 Python 3 或在项目根目录创建 .venv 虚拟环境。"
}

function Resolve-NpmCommand {
    $npmCmd = Get-Command npm.cmd -ErrorAction SilentlyContinue
    if ($npmCmd) {
        return $npmCmd.Source
    }
    $npmFallback = Get-Command npm -ErrorAction SilentlyContinue
    if ($npmFallback) {
        return $npmFallback.Source
    }
    throw "未找到 npm，请先安装 Node.js 并确保已加入 PATH。"
}

function Test-PortInUse {
    param([int]$CheckPort)
    try {
        $listeners = [System.Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners()
        foreach ($ep in $listeners) {
            if ($ep.Port -eq $CheckPort) {
                return $true
            }
        }
    } catch {
    }
    return $false
}

function Invoke-FrontendInstallIfNeeded {
    param([string]$NpmPath, [string]$Dir)
    $nodeModules = Join-Path $Dir "node_modules"
    if (-not (Test-Path -LiteralPath $nodeModules)) {
        Write-Host "[Build] 未检测到 frontend\node_modules，正在安装前端依赖..." -ForegroundColor Cyan
        Push-Location $Dir
        try {
            & $NpmPath install
            if ($LASTEXITCODE -ne 0) {
                throw "npm install 失败（退出码 $LASTEXITCODE）。"
            }
        } finally {
            Pop-Location
        }
    }
}

function Invoke-FrontendBuild {
    param([string]$NpmPath, [string]$Dir)
    Invoke-FrontendInstallIfNeeded -NpmPath $NpmPath -Dir $Dir
    Write-Host "[Build] 正在构建前端静态资源 (frontend\dist)..." -ForegroundColor Cyan
    Push-Location $Dir
    try {
        & $NpmPath run build
        if ($LASTEXITCODE -ne 0) {
            throw "npm run build 失败（退出码 $LASTEXITCODE）。"
        }
    } finally {
        Pop-Location
    }
}

function Stop-ProcessTree {
    param([System.Diagnostics.Process]$Process)
    if ($null -eq $Process) {
        return
    }
    try {
        if (-not $Process.HasExited) {
            & taskkill.exe /PID $Process.Id /T /F *> $null
            $Process.WaitForExit(3000) | Out-Null
        }
    } catch {
    } finally {
        $Process.Dispose()
    }
}

try {
    if ($ExtraArgs) {
        for ($i = 0; $i -lt $ExtraArgs.Count; $i++) {
            $arg = $ExtraArgs[$i]
            switch -Exact ($arg) {
                "--dev" { $Dev = $true }
                "--build" { $Build = $true }
                "--lan" { $Lan = $true }
                "--help" { $Help = $true }
                "-h" { $Help = $true }
                "/?" { $Help = $true }
                "--host" {
                    if ($i + 1 -ge $ExtraArgs.Count) {
                        throw "参数 --host 缺少值。"
                    }
                    $BindHost = $ExtraArgs[++$i]
                }
                "--port" {
                    if ($i + 1 -ge $ExtraArgs.Count) {
                        throw "参数 --port 缺少值。"
                    }
                    $portText = $ExtraArgs[++$i]
                    $parsedPort = 0
                    if (-not [int]::TryParse($portText, [ref]$parsedPort) -or $parsedPort -lt 1 -or $parsedPort -gt 65535) {
                        throw "无效端口号: $portText"
                    }
                    $Port = $parsedPort
                }
                default {
                    throw "未知参数: $arg（使用 -Help 或 --help 查看帮助）"
                }
            }
        }
    }

    if ($Help) {
        Show-Usage
        exit 0
    }

    if ($Lan) {
        $BindHost = "0.0.0.0"
    }

    if ($Port -lt 1 -or $Port -gt 65535) {
        throw "无效端口号: $Port"
    }

    Set-Location $RootDir

    $python = Resolve-PythonCommand -ProjectRoot $RootDir
    $pythonDisplay = if ($python.PrefixArgs.Count -gt 0) {
        "$($python.FilePath) $($python.PrefixArgs -join ' ')"
    } else {
        $python.FilePath
    }
    Write-Host "[Env] Python: $pythonDisplay" -ForegroundColor DarkGray

    $checkArgs = @($python.PrefixArgs) + @("-c", "import fastapi, uvicorn")
    & $python.FilePath @checkArgs *> $null
    if ($LASTEXITCODE -ne 0) {
        throw "当前 Python 环境缺少 fastapi 或 uvicorn，请先运行: `"$($python.FilePath)`" -m pip install -r requirements.txt"
    }

    $displayHost = if ($BindHost -eq "0.0.0.0") { "localhost" } else { $BindHost }

    if ($Dev) {
        $npmPath = Resolve-NpmCommand
        Invoke-FrontendInstallIfNeeded -NpmPath $npmPath -Dir $FrontendDir

        if (Test-PortInUse -CheckPort $Port) {
            throw "后端端口 $Port 已被占用，请先关闭占用进程或使用 -Port 指定其他端口。"
        }
        if (Test-PortInUse -CheckPort 5173) {
            throw "前端 Vite 端口 5173 已被占用，请先关闭占用进程。"
        }
        if ($Port -ne 8000) {
            Write-Warning "frontend\vite.config.ts 默认将 /api 代理到 http://127.0.0.1:8000，当前指定后端端口为 $Port。"
        }

        Write-Host "[Dev] 正在启动 FastAPI 后端 (http://$($displayHost):$Port) 与 Vite 前端 (http://$($displayHost):5173)..." -ForegroundColor Green
        Write-Host "[Dev] 按 Ctrl+C 可同时停止前后端服务。" -ForegroundColor DarkGray

        $backendArgs = @($python.PrefixArgs) + @("-m", "uvicorn", "backend.main:app", "--reload", "--host", $BindHost, "--port", "$Port")
        $frontendArgs = @("run", "dev", "--", "--host", $BindHost)

        $backendProc = $null
        $frontendProc = $null
        try {
            $backendProc = Start-Process -FilePath $python.FilePath -ArgumentList $backendArgs -WorkingDirectory $RootDir -NoNewWindow -PassThru
            $frontendProc = Start-Process -FilePath $npmPath -ArgumentList $frontendArgs -WorkingDirectory $FrontendDir -NoNewWindow -PassThru

            while (-not $backendProc.HasExited -and -not $frontendProc.HasExited) {
                Start-Sleep -Milliseconds 300
            }

            if ($backendProc.HasExited -and $backendProc.ExitCode -ne 0) {
                throw "后端服务异常退出（退出码 $($backendProc.ExitCode)）。"
            }
            if ($frontendProc.HasExited -and $frontendProc.ExitCode -ne 0) {
                throw "前端服务异常退出（退出码 $($frontendProc.ExitCode)）。"
            }
        } finally {
            Stop-ProcessTree -Process $frontendProc
            Stop-ProcessTree -Process $backendProc
        }
    } else {
        if ($Build -or -not (Test-Path -LiteralPath $DistDir)) {
            $npmPath = Resolve-NpmCommand
            Invoke-FrontendBuild -NpmPath $npmPath -Dir $FrontendDir
        }

        if (Test-PortInUse -CheckPort $Port) {
            throw "端口 $Port 已被占用，请先关闭占用进程或使用 -Port 指定其他端口。"
        }

        Write-Host "[Prod] 启动一体化选股 Web 服务：http://$($displayHost):$Port" -ForegroundColor Green
        Write-Host "[Prod] 按 Ctrl+C 停止服务。" -ForegroundColor DarkGray

        $uvicornArgs = @($python.PrefixArgs) + @("-m", "uvicorn", "backend.main:app", "--host", $BindHost, "--port", "$Port")
        & $python.FilePath @uvicornArgs
        exit $LASTEXITCODE
    }
} catch {
    Write-Host "[Error] $($_.Exception.Message)" -ForegroundColor Red
    if (Test-LaunchedByExplorer) {
        Write-Host ""
        Read-Host "按 Enter 键关闭窗口" | Out-Null
    }
    exit 1
}
