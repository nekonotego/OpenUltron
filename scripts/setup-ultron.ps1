# One-click setup for Ultron (Windows PowerShell 5.1+).
# Installs uv and Node.js if missing, the Python and UI dependencies, creates
# %USERPROFILE%\.openjarvis\cloud-keys.env from the template (never overwrites
# yours), then starts Ultron. It never reads or prints your API key.
$ErrorActionPreference = "Stop"
Set-Location -LiteralPath (Split-Path $PSScriptRoot -Parent)
$log = Join-Path $PWD "setup-ultron.log"
Start-Transcript -Path $log -Append | Out-Null
function Say($m) { Write-Host "`n== $m" -ForegroundColor Cyan }
function Install-WithWinget($id, $name, $page) {
    if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
        throw "Please install $name from $page , then run Setup again."
    }
    winget install -e --id $id --accept-source-agreements --accept-package-agreements --silent
    # Each folder once: a PATH over 8191 characters makes cmd find nothing at all.
    $all = [Environment]::GetEnvironmentVariable("Path", "Machine"), [Environment]::GetEnvironmentVariable("Path", "User"), $env:Path
    $env:Path = (($all -join ";").Split(";") | Where-Object { $_ } | Select-Object -Unique) -join ";"
}
$failed = $false
try {
    $free = [math]::Round((Get-Item -LiteralPath $PWD.Path).PSDrive.Free / 1GB)
    if ($free -lt 12) { throw "Ultron needs about 12 GB of free disk space; this drive has $free GB." }

    Say "1/5 uv"
    if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
        Say "Installing uv (Python package manager)"
        powershell -NoProfile -ExecutionPolicy Bypass -Command "irm https://astral.sh/uv/install.ps1 | iex"
        $env:Path = "$env:USERPROFILE\.local\bin;$env:Path"
    }
    uv --version

    Say "2/5 Python dependencies (first time: 5-10 minutes)"
    # A running Ultron holds files in .venv open, and Windows then refuses to update
    # them. Stop only the Python and Node processes that run from this folder.
    $here = $PWD.Path
    $mine = Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {
        ($_.ExecutablePath -and $_.ExecutablePath.StartsWith("$here\.venv\", "OrdinalIgnoreCase")) -or
        # an older copy in another folder: it would stay the one that runs
        ($_.Name -like "python*" -and $_.CommandLine -like "*-m ultron.*") -or
        ($_.Name -eq "node.exe" -and $_.CommandLine -and $_.CommandLine.IndexOf($here, [StringComparison]::OrdinalIgnoreCase) -ge 0)
    }
    if ($mine) {
        Write-Host "Stopping the running Ultron first ($(@($mine).Count) processes)"
        $mine | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
        Start-Sleep -Seconds 2
    }
    $extras = @("--extra", "desktop", "--extra", "voice", "--extra", "ultron-desktop", "--extra", "browser")
    # nvidia-smi is not always on PATH; the display adapter list always names the GPU.
    $nvidia = (Get-Command nvidia-smi -ErrorAction SilentlyContinue) -or
        (Get-CimInstance Win32_VideoController -ErrorAction SilentlyContinue | Where-Object { $_.Name -match "NVIDIA" })
    if ($nvidia) {
        Write-Host "NVIDIA GPU found: adding the CUDA libraries for fast, accurate speech (~1.25 GB)"
        $extras += @("--extra", "gpu")
    }
    uv sync @extras
    if ($LASTEXITCODE -ne 0) { throw "uv sync failed" }

    Say "3/5 Node.js 22+"
    $ok = $false
    if (Get-Command node -ErrorAction SilentlyContinue) {
        $major = [int]((node -v).TrimStart("v").Split(".")[0])
        $ok = $major -ge 22
    }
    if (-not $ok) {
        Say "Installing Node.js LTS with winget"
        Install-WithWinget "OpenJS.NodeJS.LTS" "Node.js 22 or newer" "https://nodejs.org"
    }
    node -v

    Say "4/5 UI dependencies"
    Push-Location frontend
    npm install --engine-strict=false --no-audit --no-fund
    $rc = $LASTEXITCODE
    Pop-Location
    if ($rc -ne 0) { throw "npm install failed" }

    # The free model on this PC: Ultron's AI until you choose another, and its eyes for
    # "what's on my screen" (screenshots never leave the PC). Ollama runs it.
    # A failure here never stops the setup: Ultron works with a ChatGPT plan or a key.
    Say "Free local AI (Ollama, about 3 GB the first time)"
    try {
        if (-not (Get-Command ollama -ErrorAction SilentlyContinue)) {
            Install-WithWinget "Ollama.Ollama" "Ollama" "https://ollama.com/download"
            $local = Join-Path $env:LOCALAPPDATA "Programs\Ollama"
            if (Test-Path (Join-Path $local "ollama.exe")) { $env:Path = "$local;$env:Path" }
        }
        if (Get-Command ollama -ErrorAction SilentlyContinue) {
            # Right after installing, Ollama's server may not be up yet: start it hidden.
            try { Invoke-WebRequest -UseBasicParsing -TimeoutSec 2 http://127.0.0.1:11434 | Out-Null }
            catch {
                Start-Process ollama -ArgumentList "serve" -WindowStyle Hidden
                Start-Sleep -Seconds 5
            }
            $vision = if ($env:ULTRON_VISION_MODEL) { $env:ULTRON_VISION_MODEL } else { "qwen3.5:2b" }
            ollama pull $vision
            if ($LASTEXITCODE -ne 0) { Write-Host "Local AI not downloaded: choose another AI in Ultron's window. It can't see the screen yet." -ForegroundColor Yellow }
        } else {
            Write-Host "Ollama not installed: choose another AI in Ultron's window. It can't see the screen yet." -ForegroundColor Yellow
        }
    } catch {
        Write-Host "Local AI skipped: $_" -ForegroundColor Yellow
    }

    Say "5/5 Settings"
    $cfgDir = Join-Path $env:USERPROFILE ".openjarvis"
    New-Item -ItemType Directory -Force $cfgDir | Out-Null
    $keys = Join-Path $cfgDir "cloud-keys.env"
    if (-not (Test-Path $keys)) {
        # The language of this Windows first, then the others Ultron speaks.
        $mine = (Get-UICulture).TwoLetterISOLanguageName
        $langs = (@($mine, "en", "zh", "ja", "es") | Where-Object { $_ -in "en", "zh", "ja", "es" } | Select-Object -Unique) -join ","
        $template = [IO.File]::ReadAllText((Join-Path $PWD.Path "configs\ultron\cloud-keys.example.env"))
        [IO.File]::WriteAllText($keys, ($template -replace "(?m)^ULTRON_LANGS=[a-z,]*", "ULTRON_LANGS=$langs"))
        Write-Host "Created $keys"
    }
    Write-Host "Ultron's window opens with a short guide: choose an AI (ChatGPT plan, API key, or the free one on this PC)." -ForegroundColor Yellow

    Say "Starting Ultron"
    Start-Process -FilePath (Join-Path $PWD "Start Ultron.cmd") -WorkingDirectory $PWD
    # Is it this one that runs, and not an older copy from another folder?
    $mine = $null
    foreach ($try in 1..30) {
        Start-Sleep -Seconds 2
        $mine = Get-CimInstance Win32_Process -ErrorAction SilentlyContinue |
            Where-Object { $_.ExecutablePath -and $_.ExecutablePath.StartsWith("$here\.venv\", "OrdinalIgnoreCase") }
        if ($mine) { break }
    }
    if (-not $mine) { throw "Ultron didn't start from this folder. Quit the Ultron near the clock if there is one, then double-click Start Ultron.cmd" }
    Write-Host "Done. Ultron's icon appears near the clock. The first start downloads the speech models (1-2 GB): give it a few minutes." -ForegroundColor Green
}
catch {
    $failed = $true
    Write-Host "Setup failed: $_" -ForegroundColor Red
    Write-Host "Full log: $log" -ForegroundColor Red
}
finally {
    Stop-Transcript | Out-Null
}
if ($failed) { Read-Host "Press Enter to close"; exit 1 }
Start-Sleep -Seconds 10
