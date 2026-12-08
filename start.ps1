param([int]$Port = 8080, [int]$Delay = 300, [ValidateSet('socket','shm')][string]$Ipc = 'socket', [string]$Disk = 'state/disk.img')
$ErrorActionPreference = 'Stop'
if ($Port -lt 1 -or $Port -gt 65535 -or $Delay -lt 0 -or $Delay -gt 2000) { throw 'Invalid port or delay.' }
$osProjectPath = $PSScriptRoot.Replace('\','/').Replace('D:','/mnt/d')
if (-not $osProjectPath.StartsWith('/mnt/d/')) { throw 'Use the current D: workspace or start from Linux manually.' }
# Launch foreground in this terminal. Ctrl+C lets the server stop its own worker pool.
$osDiskPath = $Disk.Replace('\','/')
$osLaunch = "cd '$($osProjectPath.Replace("'", "'\''"))' && make all && exec build/oslab --disk '$($osDiskPath.Replace("'", "'\''"))' --disk-mb 128 --workers 4 --port $Port --delay $Delay --ipc $Ipc --cache 64 --speculative"
& 'C:\Windows\System32\wsl.exe' -d Ubuntu -- bash -lc $osLaunch
exit $LASTEXITCODE
