# One-click setup for the multilingual Ultron fork (Windows PowerShell 5.1+).
# Installs uv and Node.js if missing, the Python and UI dependencies, creates
# %USERPROFILE%\.openjarvis\cloud-keys.env from the template (never overwrites
# yours), then starts Ultron. It never reads or prints your API key.
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)
$log = Join-Path $PWD "setup-ultron.log"
Start-Transcript -Path $log -Append | Out-Null
function Say($m) { Write-Host "`n== $m" -ForegroundColor Cyan }
$failed = $false
try {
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
        winget install -e --id OpenJS.NodeJS.LTS --accept-source-agreements --accept-package-agreements --silent
        $env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [Environment]::GetEnvironmentVariable("Path", "User")
    }
    node -v

    Say "4/5 UI dependencies"
    Push-Location frontend
    npm install --engine-strict=false --no-audit --no-fund
    $rc = $LASTEXITCODE
    Pop-Location
    if ($rc -ne 0) { throw "npm install failed" }

    # Seeing the screen ("what does ChatGPT say?") needs a small local vision model:
    # screenshots never leave the PC. Ollama runs it; it stays in the tray.
    # A failure here never stops the setup: Ultron works without it, only blind.
    Say "Local vision model (Ollama, about 3 GB the first time)"
    try {
        if (-not (Get-Command ollama -ErrorAction SilentlyContinue)) {
            winget install -e --id Ollama.Ollama --accept-source-agreements --accept-package-agreements --silent
            $env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [Environment]::GetEnvironmentVariable("Path", "User")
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
            if ($LASTEXITCODE -ne 0) { Write-Host "Vision model not downloaded; Ultron can't see the screen yet." -ForegroundColor Yellow }
        } else {
            Write-Host "Ollama not installed; Ultron can't see the screen yet." -ForegroundColor Yellow
        }
    } catch {
        Write-Host "Vision setup skipped: $_" -ForegroundColor Yellow
    }

    Say "5/5 Settings"
    $cfgDir = Join-Path $env:USERPROFILE ".openjarvis"
    New-Item -ItemType Directory -Force $cfgDir | Out-Null
    $keys = Join-Path $cfgDir "cloud-keys.env"
    if (-not (Test-Path $keys)) {
        Copy-Item "configs\ultron\cloud-keys.zh.example.env" $keys
        Write-Host "Created $keys"
    }
    $text = Get-Content $keys -Raw -Encoding UTF8
    function Setting($name) {
        if ($text -match "(?m)^[ \t]*$name[ \t]*=[ \t]*([^\s#]*)") { return $Matches[1] } else { return "" }
    }
    $names = @{ claude = "ANTHROPIC_API_KEY"; openai = "OPENAI_API_KEY"; gemini = "GEMINI_API_KEY";
        deepseek = "DEEPSEEK_API_KEY"; glm = "ZAI_API_KEY"; openrouter = "OPENROUTER_API_KEY";
        nvidia = "NVIDIA_API_KEY"; custom = "ULTRON_API_KEY" }
    $provider = Setting "ULTRON_PROVIDER"
    if ($provider -and $names.ContainsKey($provider) -and -not (Setting $names[$provider])) {
        Write-Host ""
        Write-Host "Ultron's brain needs an API key. Notepad opens the settings file:" -ForegroundColor Yellow
        Write-Host "paste your key after $($names[$provider])= , save, close Notepad, and setup continues." -ForegroundColor Yellow
        Write-Host "No key? A free one: ULTRON_PROVIDER=nvidia and NVIDIA_API_KEY=nvapi-... from build.nvidia.com" -ForegroundColor Yellow
        Start-Process notepad $keys -Wait
    }

    Say "Starting Ultron"
    Start-Process -FilePath (Join-Path $PWD "Start Ultron.cmd") -WorkingDirectory $PWD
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
