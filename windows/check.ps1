<#
.SYNOPSIS
  BIP on Windows self-check: verifies the setup, then runs a 60-second smoke test.

.DESCRIPTION
  Setup checks never load a model. The smoke test starts llama-server and the engine
  (through start-windows.ps1 -NoShell), checks health, a UI Automation capture of the
  window in front, one dry-run decision, local speech-to-text and the voice route,
  confirms everything listens on 127.0.0.1, then stops what it started.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File windows\check.ps1
  powershell -ExecutionPolicy Bypass -File windows\check.ps1 -SkipSmoke   # setup checks only
#>
param(
    [switch]$SkipSmoke,
    [int]$SmokeSeconds = 60
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Engine = Join-Path $Root "engine"
$Python = Join-Path $Engine ".venv\Scripts\python.exe"
$BinCache = Join-Path $env:USERPROFILE ".cache\plov-bin"
$Model = if ($env:PLOV_MODEL_PATH) { $env:PLOV_MODEL_PATH } else { Join-Path $env:USERPROFILE ".cache\plov-models\Qwen3.5-2B-Q4_K_M.gguf" }
$EngineUrl = "http://127.0.0.1:8765"
$script:failures = 0
$script:warnings = 0

function Report([string]$Status, [string]$Name, [string]$Detail = "") {
    $color = @{ PASS = "Green"; WARN = "Yellow"; FAIL = "Red"; INFO = "Gray" }[$Status]
    Write-Host ("  [{0}] {1,-30} {2}" -f $Status, $Name, $Detail) -ForegroundColor $color
    if ($Status -eq "FAIL") { $script:failures++ }
    if ($Status -eq "WARN") { $script:warnings++ }
}

function Invoke-Engine([string]$Path, $Body = $null, [string]$ContentType = "application/json", [int]$Timeout = 30) {
    $params = @{ Uri = "$EngineUrl$Path"; TimeoutSec = $Timeout; UseBasicParsing = $true }
    if ($null -ne $Body) {
        $params.Method = "Post"; $params.ContentType = $ContentType
        # Assign inside the branches: an `if` used as an expression unrolls byte[] into object[].
        if ($Body -is [byte[]]) { $params.Body = $Body } else { $params.Body = ($Body | ConvertTo-Json -Compress) }
    }
    return (Invoke-WebRequest @params).Content | ConvertFrom-Json
}

Write-Host ""
Write-Host "BIP on Windows - self-check" -ForegroundColor Cyan
Write-Host ""

# --- Setup (no model is loaded) ------------------------------------------------------
$os = Get-CimInstance Win32_OperatingSystem
if ([int]$os.BuildNumber -ge 22000) { Report PASS "Windows 11" "$($os.Caption) build $($os.BuildNumber)" }
else { Report WARN "Windows 11" "build $($os.BuildNumber); Windows 11 is the tested target" }

if (Test-Path $Python) {
    $imports = "fastapi,uvicorn,httpx,websockets,pydantic,numpy,comtypes,uiautomation,webview,sounddevice,keyboard,faster_whisper"
    $missing = & $Python -c "import importlib.util as u; print(','.join(m for m in '$imports'.split(',') if u.find_spec(m) is None))"
    if ($missing) { Report FAIL "Python packages" "missing: $missing (run start-windows.ps1 -Setup)" }
    else { Report PASS "Python venv + packages" (& $Python -c "import sys; print(sys.version.split()[0])") }
    $phonon = & $Python -c "import importlib.util as u; print('yes' if u.find_spec('ptts') else 'no')"
    if ($phonon -eq "yes") { Report PASS "Gradium Phonon (offline)" "ptts installed" }
    else { Report INFO "Gradium Phonon (offline)" "not installed (optional; see docs/WINDOWS.md)" }
} else {
    Report FAIL "Python venv" "engine\.venv missing (run start-windows.ps1 -Setup)"
}

$llama = Get-ChildItem $BinCache -Filter llama-server.exe -Recurse -ErrorAction SilentlyContinue | Select-Object -First 1
if ($env:PLOV_LLAMA_BIN) { $llama = Get-Item $env:PLOV_LLAMA_BIN -ErrorAction SilentlyContinue }
if ($llama) { Report PASS "llama-server (CUDA build)" $llama.FullName } else { Report FAIL "llama-server" "not found under $BinCache" }

if (Test-Path $Model) { Report PASS "Model" ("{0} ({1:N2} GB)" -f (Split-Path -Leaf $Model), ((Get-Item $Model).Length / 1GB)) }
else { Report FAIL "Model" "$Model not found" }
$lora = if ($env:BIB_TRAINED_LORA_PATH) { $env:BIB_TRAINED_LORA_PATH } else { Join-Path $env:USERPROFILE ".cache\plov-models\bib-distil-qwen35-2b\bib-qwen35-2b-lora-f16.gguf" }
if (Test-Path $lora) { Report PASS "Distil LoRA" (Split-Path -Leaf $lora) }
else { Report WARN "Distil LoRA" "$lora not found; the base model runs without the trained adapter" }
$execModel = if ($env:BIP_WIN_EXECUTOR_MODEL) { $env:BIP_WIN_EXECUTOR_MODEL } else {
    @("bip-windows-qwen35-2b-Q4_K_M.gguf", "Qwen3-4B-Instruct-2507-Q4_K_M.gguf") | ForEach-Object { Join-Path $env:USERPROFILE ".cache\plov-models\$_" } |
        Where-Object { Test-Path $_ } | Select-Object -First 1 }
if ($execModel -and (Test-Path $execModel)) { Report PASS "Bip executor model" ("{0} ({1:N2} GB)" -f (Split-Path -Leaf $execModel), ((Get-Item $execModel).Length / 1GB)) }
else { Report WARN "Bip executor model" "no Qwen3-4B-Instruct-2507-Q4_K_M.gguf in .cache\plov-models; the 21-tool harness stays off" }

$smi = Get-Command nvidia-smi -ErrorAction SilentlyContinue
if ($smi) {
    $gpu = (& nvidia-smi --query-gpu=name,memory.used,memory.total,temperature.gpu --format=csv,noheader) -join "; "
    Report PASS "NVIDIA GPU" $gpu
} else { Report WARN "NVIDIA GPU" "nvidia-smi not found; llama-server CUDA build needs an NVIDIA driver" }

$wv2 = @("HKLM:\SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}",
         "HKCU:\Software\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}") |
    Where-Object { Test-Path $_ } | Select-Object -First 1
if ($wv2) { Report PASS "WebView2 runtime" (Get-ItemProperty $wv2).pv } else { Report WARN "WebView2 runtime" "not found; the panel needs it" }

$envFile = Join-Path $Root ".env"
$hasKey = (Test-Path $envFile) -and (Select-String -Path $envFile -Pattern "^\s*GRADIUM_API_KEY\s*=\s*\S+" -Quiet)
if ($hasKey -or $env:GRADIUM_API_KEY) { Report PASS "Gradium Realtime voice" "GRADIUM_API_KEY set (value not shown)" }
else { Report WARN "Gradium Realtime voice" "no GRADIUM_API_KEY in .env; voice falls back to Phonon or SAPI" }

$ram = [math]::Round($os.FreePhysicalMemory / 1MB, 1)
if ($ram -ge 2) { Report PASS "Free RAM" "$ram GB" } else { Report WARN "Free RAM" "$ram GB free; close apps if BIP feels slow" }

foreach ($port in 8080, 8081, 8765) {
    $owner = Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($owner) { Report WARN "Port $port" "already in use by PID $($owner.OwningProcess)" } else { Report PASS "Port $port" "free" }
}

if (Test-Path $Python) {
    $mic = & $Python -c "import sounddevice as sd; d = sd.query_devices(kind='input'); print(d['name'])" 2>$null
    if ($mic) { Report PASS "Microphone" $mic } else { Report WARN "Microphone" "no default input device (push-to-talk needs one)" }
}

if (Test-Path (Join-Path $Root "buddy-ui\node_modules")) { Report PASS "buddy-ui" "installed (full buddy UI)" }
else { Report INFO "buddy-ui" "not installed: built-in panel is used (start-windows.ps1 -SetupUI installs it)" }

# --- 60-second smoke test ---------------------------------------------------------------
if (-not $SkipSmoke -and $script:failures -eq 0) {
    Write-Host ""
    Write-Host "Smoke test (up to $SmokeSeconds s)..." -ForegroundColor Cyan
    $deadline = (Get-Date).AddSeconds($SmokeSeconds)
    $launcher = Start-Process -FilePath "powershell.exe" -WindowStyle Hidden -PassThru -ArgumentList @(
        "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "`"$(Join-Path $PSScriptRoot 'start-windows.ps1')`"", "-NoShell", "-NoUi")
    try {
        $up = $false
        while ((Get-Date) -lt $deadline) {
            try { Invoke-Engine "/health" -Timeout 10 | Out-Null; $up = $true; break } catch { Start-Sleep -Milliseconds 500 }
        }
        if (-not $up) { throw "engine did not come up within $SmokeSeconds s (see $env:TEMP\bib-windows)" }

        $health = Invoke-Engine "/api/health"
        if ($health.llama_ready) { Report PASS "Engine + model" "$($health.llama_model), ax=$($health.ax_backend), telemetry=$($health.telemetry_engine)" }
        else { Report FAIL "Engine + model" "llama-server not ready" }

        $sw = [Diagnostics.Stopwatch]::StartNew()
        $ax = Invoke-Engine "/api/ax?max_nodes=150"
        $count = @($ax.elements).Count
        if ($count -gt 0) { Report PASS "UI Automation capture" ("{0} elements from '{1}' in {2} ms" -f $count, $ax.app.name, $sw.ElapsedMilliseconds) }
        else { Report WARN "UI Automation capture" "0 elements from the window in front ($($ax.error))" }

        $sw.Restart()
        $cmd = Invoke-Engine "/api/command" @{ prompt = "where is the search box?"; dry_run = $true } -Timeout 60
        Report PASS "Decision (dry run)" ("action={0} target='{1}' in {2} ms (ax {3}, llm {4})" -f $cmd.action, $cmd.target_label, $sw.ElapsedMilliseconds, $cmd.ax_ms, $cmd.llm_ms)

        if ($execModel -and (Test-Path $execModel)) {
            # The executor only answers here (no tool runs): one Bip contract row, expect open_app(Notepad).
            $probe = & $Python (Join-Path $PSScriptRoot "eval_bip_contract.py") --probe 2>$null
            if ($probe -match "open_app" -and $probe -match "(?i)notepad") { Report PASS "Bip executor (21 tools)" $probe }
            else { Report FAIL "Bip executor (21 tools)" "expected open_app(Notepad), got: $probe" }
        }

        $wavPath = Join-Path $env:TEMP "bib-check.wav"
        & $Python -c @"
import comtypes.client as c
s = c.CreateObject('SAPI.SpFileStream'); f = c.CreateObject('SAPI.SpAudioFormat'); f.Type = 18
s.Format = f; s.Open(r'$wavPath', 3); v = c.CreateObject('SAPI.SpVoice'); v.AudioOutputStream = s
v.Speak('Where is my Downloads folder?'); s.Close()
"@
        $sw.Restart()
        $stt = Invoke-Engine "/api/voice/transcribe" ([IO.File]::ReadAllBytes($wavPath)) "audio/wav" 60
        if ($stt.ok -and $stt.text -match "download") { Report PASS "Speech-to-text" ("'{0}' in {1} ms ({2})" -f $stt.text, $sw.ElapsedMilliseconds, $stt.device) }
        else { Report FAIL "Speech-to-text" "heard '$($stt.text)' $($stt.error)" }

        $speak = Invoke-Engine "/api/voice/speak" @{ text = "BIP self check complete."; play = $false } -Timeout 30
        $label = switch ($speak.provider) { "online_gradium" { "Gradium Realtime" } "offline_phonon" { "Gradium Phonon" } default { "SAPI last-resort fallback" } }
        if ($speak.provider -in "online_gradium", "offline_phonon") { Report PASS "Voice route" "$label ($($speak.latency_ms) ms)" }
        else { Report WARN "Voice route" "${label}: add GRADIUM_API_KEY to .env or install Phonon" }

        $listen = Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue | Where-Object { $_.LocalPort -in 8080, 8765 }
        $exposed = @($listen | Where-Object { $_.LocalAddress -ne "127.0.0.1" })
        if ($listen -and -not $exposed) { Report PASS "Loopback only" "8080 and 8765 listen on 127.0.0.1" }
        else { Report FAIL "Loopback only" "non-loopback listeners: $($exposed.LocalAddress -join ', ')" }

        $stats = Invoke-Engine "/api/stats"
        Report INFO "Cloud bytes (local loop)" "$($stats.bytes_sent_cloud)"
    } catch {
        Report FAIL "Smoke test" $_.Exception.Message
    } finally {
        & taskkill.exe /PID $launcher.Id /T /F 2>$null | Out-Null
    }
} elseif (-not $SkipSmoke) {
    Report INFO "Smoke test" "skipped: fix the failures above first"
}

Write-Host ""
if ($script:failures -eq 0) { Write-Host "Self-check passed ($($script:warnings) warning(s))." -ForegroundColor Green; exit 0 }
Write-Host "Self-check found $($script:failures) failure(s). Logs: $env:TEMP\bib-windows" -ForegroundColor Red
exit 1
