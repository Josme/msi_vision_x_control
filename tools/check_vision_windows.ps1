<#
.SYNOPSIS
Read MSI Center's CC_Engine settings and recent Vision HMI commands.
.EXAMPLE
.\tools\check_vision_windows.ps1 -Last 8
.EXAMPLE
.\tools\check_vision_windows.ps1 -WatchSeconds 60
Move the original MSI HMI brightness slider, use Sleep, then wake the panel.
Log entries are commands and HMIBrightness is a registry value. Neither is
a direct measurement of the panel's light output or electrical power.
#>
[CmdletBinding()]
param(
    [ValidateRange(0, 3600)]
    [int]$WatchSeconds = 0,
    [ValidateRange(1, 100)]
    [int]$Last = 10
)

$engineKey = 'HKLM:\SOFTWARE\MSI\MSI Center\CC_Engine'
if ([Environment]::Is64BitProcess) {
    $engineKey = 'HKLM:\SOFTWARE\WOW6432Node\MSI\MSI Center\CC_Engine'
}
$programs = ${env:ProgramFiles(x86)}
if (-not $programs) { $programs = $env:ProgramFiles }
$logDir = Join-Path $programs 'MSI\MSI Center\Log\CC_Engine'

function Get-VisionRegistrySummary {
    $settings = Get-ItemProperty -LiteralPath $engineKey -ErrorAction SilentlyContinue
    if ($null -eq $settings) { return 'CC_Engine registry key unavailable' }
    $address = 'unknown'
    if ($null -ne $settings.ECAddress) {
        $address = '0x{0:X4}' -f [int]$settings.ECAddress
    }
    return 'SuperIO={0}  ECAddress={1}  HMIBrightness={2}' -f (
        $settings.SuperIO, $address, $settings.HMIBrightness
    )
}

function Get-VisionCommands {
    $logs = Get-ChildItem -LiteralPath $logDir -Filter 'CC_Engine_*.txt' -File -ErrorAction SilentlyContinue |
        Sort-Object LastWriteTime -Descending | Select-Object -First 3
    $pattern = '^\s*(\d{4}/\d{2}/\d{2} \d\d:\d\d:\d\d\.\d+)\s+Response\s*:\s*HMI;(\d{1,3})\s*$'
    foreach ($log in $logs) {
        foreach ($line in (Get-Content -LiteralPath $log.FullName -Tail 3000 -ErrorAction SilentlyContinue)) {
            if ($line -match $pattern) {
                '{0}  HMI;{1}' -f $Matches[1], $Matches[2]
            }
        }
    }
}

Write-Output "Registry  $engineKey"
$previous = Get-VisionRegistrySummary
Write-Output $previous
Write-Output "Logs      $logDir"
$history = @(Get-VisionCommands | Sort-Object -Unique)
if ($history.Count) {
    $history | Select-Object -Last $Last
} else {
    Write-Output 'No recent HMI commands found or log unavailable.'
}
if (-not $WatchSeconds) { return }

Write-Output "Watching for $WatchSeconds seconds. Use the MSI HMI slider, Sleep and wake."
$timer = [Diagnostics.Stopwatch]::StartNew()
$nextLog = 1000
do {
    Start-Sleep -Milliseconds 250
    $current = Get-VisionRegistrySummary
    if ($current -ne $previous) {
        Write-Output ('{0}  {1}' -f (Get-Date -Format 'HH:mm:ss.fff'), $current)
        $previous = $current
    }
    if ($timer.ElapsedMilliseconds -ge $nextLog -or $timer.Elapsed.TotalSeconds -ge $WatchSeconds) {
        $commands = @(Get-VisionCommands | Sort-Object -Unique)
        foreach ($command in $commands) {
            if ($history -notcontains $command) { Write-Output $command }
        }
        if ($commands.Count) { $history = $commands }
        $nextLog = $timer.ElapsedMilliseconds + 1000
    }
} while ($timer.Elapsed.TotalSeconds -lt $WatchSeconds)
