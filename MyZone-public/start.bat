@echo off
rem =============================================================
rem  MyZone 一键启动：先检测环境，再起服务
rem
rem    start.bat               检测并启动，自动打开浏览器
rem    start.bat -nobrowser    不自动开浏览器
rem    start.bat -check        只检测不启动（排查用，退出码 0 正常 / 2 有问题）
rem    start.bat -install      缺依赖时自动建 .venv 并安装
rem    start.bat -port 8000    指定端口（默认 8000 起，自动找空闲）
rem
rem  检测项：项目文件 / Python / 依赖 / 提示词模板 / 数据与区域 / 端口 / 模型服务
rem =============================================================

chcp 936 >nul
setlocal enabledelayedexpansion
cd /d "%~dp0"
title MyZone 多元宇宙工作台

set "NOBROWSER="
set "CHECKONLY="
set "INSTALL="
set "WANTPORT="
set "ERRS=0"

:parse_args
if "%~1"=="" goto args_done
if /i "%~1"=="-nobrowser" set "NOBROWSER=1"
if /i "%~1"=="-check" set "CHECKONLY=1"
if /i "%~1"=="-install" set "INSTALL=1"
if /i "%~1"=="-port" goto take_port
shift
goto parse_args
:take_port
shift
set "WANTPORT=%~1"
shift
goto parse_args
:args_done

if not exist "logs" md "logs" >nul 2>&1
set "LOG=logs\startup.log"
set "TMPV=%TEMP%\myzone_ver.txt"
set "TMPD=%TEMP%\myzone_data.txt"
set "TMPM=%TEMP%\myzone_missing.txt"

echo.
echo =============================================================
echo   MyZone  ·  环境检测
echo =============================================================
echo.>> "%LOG%"
echo [%DATE% %TIME%] ===== 环境检测 =====>> "%LOG%"

rem ---------------- 1. 项目文件 ----------------
if not exist "src\api\app.py" ( call :fail "缺少 src\api\app.py，这不是完整的项目目录" )
if not exist "web\index.html" ( call :fail "缺少 web\index.html，面板文件不见了" )
if not exist "requirements.txt" ( call :fail "缺少 requirements.txt" )
if "%ERRS%"=="0" ( call :ok "项目文件齐全" )

rem ---------------- 2. Python ----------------
set "PYEXE="
set "PYARGS="
set "HASVENV="
if exist ".venv\Scripts\python.exe" (
  set "PYEXE=%CD%\.venv\Scripts\python.exe"
  set "HASVENV=1"
)
if not defined PYEXE (
  where py >nul 2>&1
  if not errorlevel 1 (
    set "PYEXE=py"
    set "PYARGS=-3"
  )
)
if not defined PYEXE (
  where python >nul 2>&1
  if not errorlevel 1 set "PYEXE=python"
)
if not defined PYEXE (
  call :fail "找不到 Python，先装一个 3.10 以上的版本（python.org，安装时勾 Add to PATH）"
  goto abort
)

rem ---------------- 2.5 装依赖前先确保有 .venv ----------------
if not defined INSTALL goto after_venv
if defined HASVENV goto after_venv
call :say "创建虚拟环境 .venv ..."
"%PYEXE%" %PYARGS% -m venv .venv
if errorlevel 1 (
  call :fail "创建 .venv 失败，确认磁盘可写、Python 安装完整"
  goto abort
)
set "PYEXE=%CD%\.venv\Scripts\python.exe"
set "PYARGS="
set "HASVENV=1"
call :ok "已创建 .venv"
:after_venv

set "PYVER="
"%PYEXE%" %PYARGS% -c "import sys;print('.'.join(map(str,sys.version_info[:3])));sys.exit(0 if sys.version_info>=(3,10) else 1)" > "%TMPV%" 2>nul
set /p PYVER=<"%TMPV%"
if not defined PYVER set "PYVER=未知版本"
if errorlevel 1 (
  call :fail "Python 版本太低（!PYVER!），本项目要 3.10 以上"
) else (
  if defined HASVENV (
    call :ok "Python !PYVER!（项目自带的 .venv）"
  ) else (
    call :warn "Python !PYVER!（没有 .venv，用的是系统解释器，建议跑一次 -install）"
  )
)

rem ---------------- 3. 依赖 ----------------
"%PYEXE%" %PYARGS% -c "import importlib.util as u;mods=['fastapi','uvicorn','pydantic','httpx'];print(' '.join(m for m in mods if u.find_spec(m) is None))" > "%TMPM%" 2>nul
set "MISSING="
set /p MISSING=<"%TMPM%"
if not "%MISSING%"=="" (
  if defined INSTALL (
    call :say "正在安装依赖：!MISSING! ..."
    "%PYEXE%" %PYARGS% -m pip install --upgrade pip >nul 2>&1
    "%PYEXE%" %PYARGS% -m pip install -r requirements.txt
    if errorlevel 1 (
      call :fail "依赖安装失败。换国内镜像再试：pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple"
      goto abort
    )
    "%PYEXE%" %PYARGS% -c "import importlib.util as u;mods=['fastapi','uvicorn','pydantic','httpx'];print(' '.join(m for m in mods if u.find_spec(m) is None))" > "%TMPM%" 2>nul
    set "MISSING="
    set /p MISSING=<"%TMPM%"
    if not "!MISSING!"=="" (
      call :fail "还是缺：!MISSING!"
      goto abort
    )
    call :ok "依赖已装好"
  ) else (
    call :fail "缺依赖：!MISSING!（运行 start.bat -install 自动安装）"
  )
) else (
  call :ok "依赖齐全（fastapi / uvicorn / pydantic / httpx）"
)

rem ---------------- 4. 提示词模板 ----------------
set "TPLN=0"
if exist "prompts" (
  for %%f in (prompts\*.txt) do set /a TPLN+=1
)
if %TPLN%==0 (
  call :fail "prompts 目录里没有提示词模板，所有玩法都会报「模板缺失」"
) else (
  call :ok "提示词模板 %TPLN% 个"
)

rem ---------------- 5. 数据与区域 ----------------
rem 让 Python 按 GBK 写临时文件，和 cmd 的 936 代码页对上，否则中文区域名会变乱码
set "PYTHONIOENCODING=gbk"
"%PYEXE%" %PYARGS% -c "import json,os;r0='默认区域';p=os.path.join('data','regions.json');d=json.load(open(p,encoding='utf-8')) if os.path.isfile(p) else {};n=len(d.get('区域',{}));r=d.get('当前区域',r0) or r0;c=1 if os.path.isfile(os.path.join('data','regions',r,'config','active_config.json')) else 0;print(str(n)+'|'+r+'|'+str(c))" > "%TMPD%" 2>nul
set "PYTHONIOENCODING="
set "DINFO="
set /p DINFO=<"%TMPD%"
if not defined DINFO set "DINFO=0|默认区域|0"
set "RN=0"
set "RR=默认区域"
set "RC=0"
for /f "tokens=1,2,3 delims=|" %%a in ("!DINFO!") do (
  set "RN=%%a"
  set "RR=%%b"
  set "RC=%%c"
)
if "%RN%"=="0" (
  call :warn "数据：第一次运行，会自动创建 data\regions\默认区域"
) else (
  if "%RC%"=="1" (
    call :ok "数据：%RN% 个区域，当前「%RR%」，已配模型"
  ) else (
    call :warn "数据：%RN% 个区域，当前「%RR%」，还没配模型（启动后在面板 01 节配）"
  )
)

rem ---------------- 6. 端口 ----------------
rem 注意 findstr 的退出码：找到=0（有人监听），没找到=1（可用）
if not defined WANTPORT goto scan_port
set "PORT=%WANTPORT%"
call :port_busy %PORT%
if not errorlevel 1 (
  call :fail "端口 %PORT% 已经被占用，换一个：start.bat -port 8100"
  goto abort
)
goto port_ready

:scan_port
set "PORT=8000"
:scan_loop
call :port_busy %PORT%
if errorlevel 1 goto port_ready
set /a PORT+=1
if %PORT% GTR 8099 goto no_port
goto scan_loop
:no_port
call :fail "8000 到 8099 都被占用了，用 start.bat -port 9000 指定一个"
goto abort

:port_ready
if "%PORT%"=="8000" (
  call :ok "端口 8000 可用"
) else (
  call :warn "端口 8000 被占用（可能是上次没关的窗口），本次用 %PORT%"
)

rem ---------------- 7. 模型服务 ----------------
where curl >nul 2>&1
if errorlevel 1 (
  call :warn "没有 curl，跳过模型服务探测"
) else (
  curl -s -m 2 -o nul http://127.0.0.1:11434/api/tags
  if errorlevel 1 (
    call :warn "没连上 Ollama（用 API 模型的话可以不装）"
  ) else (
    call :ok "Ollama 在跑"
  )
)

echo -------------------------------------------------------------
echo.>> "%LOG%"

if defined CHECKONLY goto check_done
if not "%ERRS%"=="0" goto abort
goto run_server

:check_done
if "%ERRS%"=="0" (
  echo   检测通过。启动：start.bat
  exit /b 0
) else (
  echo   有 %ERRS% 项没通过，见上面的 [XX]
  exit /b 2
)

:run_server
call :say "端口 %PORT%，准备启动 ..."
if not defined NOBROWSER (
  timeout /t 2 /nobreak >nul
  start "" "http://127.0.0.1:%PORT%/ui/"
)
echo.
echo =============================================================
echo   MyZone 已启动
echo   面板 : http://127.0.0.1:%PORT%/ui/
echo   文档 : http://127.0.0.1:%PORT%/docs
echo   关闭本窗口 = 停止服务
echo =============================================================
echo.
"%PYEXE%" %PYARGS% -m uvicorn --app-dir src api.app:app --host 127.0.0.1 --port %PORT%
echo.
echo [i] 服务已退出，代码 %errorlevel%
echo [i] 改过 src 里的代码要重新运行本脚本才会生效。
pause
exit /b 0

:abort
echo.
echo -------------------------------------------------------------
echo   启动已中止。按上面的提示修一下，再运行 start.bat
echo   依赖类问题直接跑：start.bat -install
if not defined CHECKONLY pause
exit /b 2

rem ---------------- 子例程 ----------------
:say
echo   %~1
echo   %~1>> "%LOG%"
goto :eof

:ok
echo   [OK] %~1
echo   [OK] %~1>> "%LOG%"
goto :eof

:warn
echo   [!!] %~1
echo   [!!] %~1>> "%LOG%"
goto :eof

:fail
set /a ERRS+=1
echo   [XX] %~1
echo   [XX] %~1>> "%LOG%"
goto :eof

:port_busy
setlocal
set "P=%~1"
netstat -ano | findstr /i "LISTENING" | findstr /c:":%P% " >nul
set "RC=%errorlevel%"
endlocal & exit /b %RC%
