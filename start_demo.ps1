param([int]$Port=8769)
$ErrorActionPreference='Stop'
$venvPython=Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
$pythonExe=if(Test-Path -LiteralPath $venvPython){$venvPython}else{(Get-Command python -ErrorAction Stop).Source}
& $pythonExe -X utf8 (Join-Path $PSScriptRoot 'src\serve.py') --port $Port
