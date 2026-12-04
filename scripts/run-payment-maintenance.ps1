$ErrorActionPreference = "Stop"
$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$PythonPath = Join-Path $ProjectRoot "venv\Scripts\python.exe"
if (-not (Test-Path $PythonPath)) {
    $PythonCommand = Get-Command python -ErrorAction Stop
    $PythonPath = $PythonCommand.Source
}
$LogDirectory = Join-Path $ProjectRoot "logs"
New-Item -ItemType Directory -Path $LogDirectory -Force | Out-Null
$LogFile = Join-Path $LogDirectory "payment-maintenance.log"
$Mutex = [System.Threading.Mutex]::new($false, "Local\CINEBOOKPaymentMaintenance")
$HasMutex = $false

try {
    try {
        $HasMutex = $Mutex.WaitOne(0)
    }
    catch [System.Threading.AbandonedMutexException] {
        # The previous process ended unexpectedly; this process now owns the mutex.
        $HasMutex = $true
    }

    if (-not $HasMutex) {
        "[$(Get-Date -Format s)] Maintenance skipped: another run is still active" | Out-File -FilePath $LogFile -Append -Encoding utf8
        exit 0
    }

    Push-Location $ProjectRoot
    try {
        "[$(Get-Date -Format s)] Payment maintenance started" | Out-File -FilePath $LogFile -Append -Encoding utf8
        & $PythonPath manage.py expire_pending_payments 2>&1 | Out-File -FilePath $LogFile -Append -Encoding utf8
        if ($LASTEXITCODE -ne 0) {
            throw "expire_pending_payments exited with code $LASTEXITCODE"
        }
        & $PythonPath manage.py finalize_paid_bookings 2>&1 | Out-File -FilePath $LogFile -Append -Encoding utf8
        if ($LASTEXITCODE -ne 0) {
            throw "finalize_paid_bookings exited with code $LASTEXITCODE"
        }
        "[$(Get-Date -Format s)] Payment maintenance completed" | Out-File -FilePath $LogFile -Append -Encoding utf8
    }
    finally {
        Pop-Location
    }
}
catch {
    "[$(Get-Date -Format s)] ERROR: $_" | Out-File -FilePath $LogFile -Append -Encoding utf8
    exit 1
}
finally {
    if ($HasMutex) {
        $Mutex.ReleaseMutex()
    }
    $Mutex.Dispose()
}
