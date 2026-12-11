param(
    [int]$Port = 8080, [int]$Delay = 300,
    [ValidateSet('socket','shm')][string]$Ipc = 'socket',
    [string]$Disk = 'state/disk.img', [switch]$NoBrowser,
    [ValidateRange(1,16)][int]$Workers = 4,
    [ValidateRange(100,600000)][int]$Timeout = 5000,
    [ValidateRange(1,16)][int]$GroupTiles = 4,
    [ValidateRange(0,20)][int]$CommitWait = 2,
    [ValidateSet('priority','fcfs','aging','fair')][string]$Policy = 'priority',
    [ValidateRange(1,600000)][int]$Aging = 1000,
    [ValidateRange(0,4096)][int]$Cache = 64,
    [ValidateRange(2,128)][int]$DiskMB = 128,
    [string]$Web = 'web', [switch]$NoSpeculative
)
$ErrorActionPreference = 'Stop'
if ($Port -lt 1 -or $Port -gt 65535 -or $Delay -lt 0 -or $Delay -gt 2000) { throw 'Invalid port or delay.' }
if ($Timeout -le $Delay + 100) { throw 'Timeout must exceed delay by more than 100 ms.' }
$osProjectPath = $PSScriptRoot.Replace('\','/').Replace('D:','/mnt/d')
if (-not $osProjectPath.StartsWith('/mnt/d/')) { throw 'Use the current D: workspace or start from Linux manually.' }
# Launch foreground in this terminal. Ctrl+C lets the server stop its own worker pool.
$osDiskPath = $Disk.Replace('\','/')
$osWebPath = $Web.Replace('\','/')
$osSpeculativeArg = if ($NoSpeculative) { '' } else { ' --speculative' }
$osLaunch = "cd '$($osProjectPath.Replace("'", "'\''"))' && make all && exec build/oslab --disk '$($osDiskPath.Replace("'", "'\''"))' --disk-mb $DiskMB --web '$($osWebPath.Replace("'", "'\''"))' --workers $Workers --port $Port --delay $Delay --ipc $Ipc --cache $Cache --timeout $Timeout --policy $Policy --aging-ms $Aging --group-tiles $GroupTiles --commit-wait-ms $CommitWait$osSpeculativeArg"
$osUrl = "http://localhost:$Port/"
Write-Host "TileLab: $osUrl (keep this terminal open; Ctrl+C stops the server)"
$osBrowserJob = $null
if (-not $NoBrowser) {
    $osBrowserJob = Start-Job -ArgumentList $osUrl -ScriptBlock {
        param($osUrl)
        $osDeadline = [DateTime]::UtcNow.AddMinutes(5)
        while ([DateTime]::UtcNow -lt $osDeadline) {
            try {
                $osRequest = [Net.HttpWebRequest]::Create("${osUrl}api/health")
                $osRequest.Proxy = $null
                $osRequest.Timeout = 1000
                $osResponse = $osRequest.GetResponse()
                $osReader = [IO.StreamReader]::new($osResponse.GetResponseStream())
                try { $osHealth = $osReader.ReadToEnd() | ConvertFrom-Json }
                finally { $osReader.Dispose(); $osResponse.Dispose() }
                if ($osHealth.ready -eq $true -and $osHealth.needs_remount -eq $false) {
                    Start-Process $osUrl
                    return
                }
            } catch { }
            Start-Sleep -Milliseconds 500
        }
    }
}
try {
    & 'C:\Windows\System32\wsl.exe' -d Ubuntu -- bash -lc $osLaunch
    $osExitCode = $LASTEXITCODE
} finally {
    if ($null -ne $osBrowserJob) { Stop-Job $osBrowserJob; Remove-Job $osBrowserJob }
}
exit $osExitCode
