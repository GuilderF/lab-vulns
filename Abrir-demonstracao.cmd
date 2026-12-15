@echo off
setlocal
cd /d "%~dp0"
echo VulnLab - Demonstracao documental local
echo Abra http://127.0.0.1:5050 no navegador e use a senha temporaria abaixo.
echo Para encerrar, pressione Ctrl+C nesta janela.
python -X utf8 painel.py --demo
if errorlevel 1 (
  echo Confira se o Python 3.11+ e o Flask estao instalados. Leia REVISAO.md.
  pause
)
endlocal
