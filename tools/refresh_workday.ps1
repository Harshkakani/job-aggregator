# Reads the Workday employers from this PC. Windows Task Scheduler starts it daily at 13:15.
# The hourly GitHub run writes to the Sheet in the first minutes of each hour. If this starts late
# (for example after the PC wakes up), it waits for a quiet part of the hour.
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
New-Item -ItemType Directory -Force "$root\out" | Out-Null
$log = "$root\out\workday_task.log"
"$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') task started" | Out-File $log -Encoding ascii
$minute = (Get-Date).Minute
if ($minute -lt 13 -or $minute -gt 20) {
    $wait = (75 - $minute) % 60
    "waiting $wait minutes so it does not overlap the hourly run" | Out-File $log -Append -Encoding ascii
    Start-Sleep -Seconds ($wait * 60)
}
cmd /c ".venv\Scripts\python.exe main.py --ats workday --full --no-browser --budget 1500 --detail-budget 600 >> out\workday_task.log 2>&1"
$code = $LASTEXITCODE
"$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') finished with exit code $code" | Out-File $log -Append -Encoding ascii
exit $code
