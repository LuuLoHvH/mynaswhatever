@echo off
:: ─────────────────────────────────────────────────────────────────────────────
::  NAS Panel — Iniciador Windows
::  Roda o painel DIRETO no Python do Windows (sem Docker).
::  Isso garante que drives USB conectados depois aparecem automaticamente.
:: ─────────────────────────────────────────────────────────────────────────────

title NAS Panel

:: Vai para a pasta onde o .bat está
cd /d "%~dp0"

:: Verifica se Python está disponível
python --version >nul 2>&1
if errorlevel 1 (
    echo [ERRO] Python nao encontrado. Instale em https://python.org
    pause
    exit /b 1
)

:: Instala dependencias se necessario
echo Verificando dependencias...
python -m pip install flask flask-cors psutil --quiet --disable-pip-version-check

:: Configura variaveis de ambiente
set NAS_USER=dell
set NAS_PASSWORD=poqw
set NAS_NAME=NAS Panel

:: Abre o browser automaticamente apos 2 segundos
start "" timeout /t 2 >nul & start http://localhost:5000

:: Sobe o servidor
echo.
echo  NAS Panel rodando em http://localhost:5000
echo  Pressione Ctrl+C para parar.
echo.
python server.py

pause
