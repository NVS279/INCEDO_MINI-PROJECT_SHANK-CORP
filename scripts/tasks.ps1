# PowerShell wrapper over the Python task runner (same tasks as Makefile / tasks.cmd).
python "$PSScriptRoot/tasks.py" @args
exit $LASTEXITCODE
