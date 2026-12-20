param([string]$TaskName = 'TikTok Comment Workflow')
$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$pythonw = Join-Path $root '.venv\Scripts\pythonw.exe'
if (-not (Test-Path -LiteralPath $pythonw)) { throw 'Create .venv and install requirements first.' }
if (-not (Test-Path -LiteralPath (Join-Path $root 'config.json'))) { throw 'Run initialize.py first.' }
if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) { throw 'Task already exists; inspect it before changing it.' }
$runner = Join-Path $root 'runner.py'
$action = New-ScheduledTaskAction -Execute $pythonw -Argument ('"' + $runner + '" run-once --platform tiktok') -WorkingDirectory $root
$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 5)
$settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 30) -StartWhenAvailable
$principal = New-ScheduledTaskPrincipal -UserId ([System.Security.Principal.WindowsIdentity]::GetCurrent().Name) -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings -Principal $principal | Out-Null
Write-Output 'Task installed. Runs while this Windows user is logged in and the computer is awake; publishing still requires runner.py arm.'
