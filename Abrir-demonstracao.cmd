@echo off
setlocal
cd /d "%~dp0"
echo VulnLab - Demonstracao documental local
echo Abra http://127.0.0.1:5050 no navegador e use a senha temporaria abaixo.
echo Para encerrar, pressione Ctrl+C nesta janela.
set "PYTHON_CMD=python"
if exist ".venv\Scripts\python.exe" set "PYTHON_CMD=.venv\Scripts\python.exe"
"%PYTHON_CMD%" -X utf8 painel.py --demo
if errorlevel 1 (
  echo Confira o Python 3.11+ e as dependencias de requirements-review.txt. Leia REVISAO.md.
  pause
)
endlocal
