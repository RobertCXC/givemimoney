@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

set "MODE=prod"
set "FORCE_BUILD=0"

:parse_args
if "%~1"=="" goto args_done
if /i "%~1"=="--dev" (
    set "MODE=dev"
) else if /i "%~1"=="-dev" (
    set "MODE=dev"
) else if /i "%~1"=="--build" (
    set "FORCE_BUILD=1"
) else if /i "%~1"=="-build" (
    set "FORCE_BUILD=1"
) else if /i "%~1"=="--help" (
    goto show_help
) else if /i "%~1"=="-h" (
    goto show_help
) else if "%~1"=="/?" (
    goto show_help
) else (
    echo [Error] 未知参数: %~1
    goto show_help_err
)
shift
goto parse_args

:args_done
set "PYTHON_CMD=python"
if exist ".venv\Scripts\python.exe" (
    set "PYTHON_CMD=.venv\Scripts\python.exe"
) else if exist "venv\Scripts\python.exe" (
    set "PYTHON_CMD=venv\Scripts\python.exe"
) else (
    python -c "import sys" >nul 2>nul
    if errorlevel 1 (
        where py >nul 2>nul
        if not errorlevel 1 set "PYTHON_CMD=py -3"
    )
)

%PYTHON_CMD% -c "import fastapi, uvicorn" >nul 2>nul
if errorlevel 1 (
    echo [Error] 当前 Python 环境缺少 fastapi 或 uvicorn，请先执行:
    echo   %PYTHON_CMD% -m pip install -r requirements.txt
    pause
    exit /b 1
)

if /i "%MODE%"=="dev" goto run_dev

if "%FORCE_BUILD%"=="1" call :build_frontend
if errorlevel 1 goto fail
if not exist "frontend\dist\index.html" call :build_frontend
if errorlevel 1 goto fail

echo [Start] http://127.0.0.1:8000 (已开启 Python 热重载 --reload，按 Ctrl+C 停止)
%PYTHON_CMD% -m uvicorn backend.main:app --reload --host 127.0.0.1 --port 8000
if errorlevel 1 goto fail
exit /b 0

:run_dev
call :ensure_node_modules
if errorlevel 1 goto fail
echo [Dev] 后端: http://127.0.0.1:8000 (Python --reload)
echo [Dev] 前端: http://127.0.0.1:5173 (Vite HMR)
start "GiveMiMoney Backend" cmd /c "%PYTHON_CMD% -m uvicorn backend.main:app --reload --host 127.0.0.1 --port 8000 || pause"
cd /d "%~dp0frontend"
call npm run dev
exit /b %errorlevel%

:ensure_node_modules
if exist "frontend\node_modules" exit /b 0
echo [Build] 安装前端依赖...
pushd frontend
call npm install
set "ERR=%errorlevel%"
popd
exit /b %ERR%

:build_frontend
call :ensure_node_modules
if errorlevel 1 exit /b 1
echo [Build] 构建前端静态资源 (frontend\dist)...
pushd frontend
call npm run build
set "ERR=%errorlevel%"
popd
exit /b %ERR%

:show_help
echo 用法:
echo   start.bat           启动一体化服务 http://127.0.0.1:8000 (支持 Python 热重载)
echo   start.bat --build   重新构建前端后启动一体化服务
echo   start.bat --dev     开发模式：同时启动后端 (:8000) 与 Vite 前端热重载 (:5173)
exit /b 0

:show_help_err
call :show_help
pause
exit /b 1

:fail
pause
exit /b 1
