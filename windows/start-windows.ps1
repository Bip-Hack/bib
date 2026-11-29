<#
.SYNOPSIS
  Starts BIP on Windows 11: llama-server (CUDA, :8080), the engine (:8765), the optional
  buddy-ui dev server (:5173) and the Windows shell (panel, overlay, push-to-talk).

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File windows\start-windows.ps1 -Setup
  powershell -ExecutionPolicy Bypass -File windows\start-windows.ps1
  powershell -ExecutionPolicy Bypass -File windows\start-windows.ps1 -ModelPath C:\models\bip-trained.gguf
  powershell -ExecutionPolicy Bypass -File windows\start-windows.ps1 -NoLora   # base model only
#>
param(
    [switch]$Setup,               # create the venv and download llama.cpp + the 2B model if missing
    [string]$ModelPath = $env:PLOV_MODEL_PATH,
    [string]$LoraPath = $env:BIB_TRAINED_LORA_PATH,  # Distil LoRA; defaults to the cached bib-distil-qwen35-2b adapter
    [switch]$NoLora,              # serve the base model without the Distil LoRA
    [string]$TrainedModelPath = $env:BIB_TRAINED_MODEL_PATH,
    [string]$LlamaServer = $env:PLOV_LLAMA_BIN,
    [switch]$NoUi,                # skip the buddy-ui dev server (built-in panel is used)
    [switch]$NoShell,             # start services only (for tests and check.ps1)
    [switch]$SetupUI,             # one-time: npm ci in buddy-ui (downloads npm packages)
    [int]$Context = 4096,         # llama-server context; 4096 fits Contract v2 prompts with room to spare
    [int]$Threads = 4,            # CPU threads for llama-server; all layers run on the GPU anyway
    [int]$IdleSeconds = 600,      # unload the model after this much idle time (0 = never)
    # Bip 21-tool executor tier (main's Bip harness, run in-process by engine\bip_windows.py).
    [string]$ExecutorModelPath = $env:BIP_WIN_EXECUTOR_MODEL,
    [string]$ExecutorLoraPath = $env:BIP_WIN_EXECUTOR_LORA,  # e.g. the Distil Windows-tuned LoRA
    [switch]$NoExecutor,          # skip the executor tier: every command uses the Contract v2 loop
    [int]$ExecutorContext = 8192  # the 21-tool schema plus a 45-element [screen] block fit in ~4k tokens
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Engine = Join-Path $Root "engine"
$BuddyUi = Join-Path $Root "buddy-ui"
$BinCache = Join-Path $env:USERPROFILE ".cache\plov-bin"
$ModelCache = Join-Path $env:USERPROFILE ".cache\plov-models"
$LlamaBuild = "b12843"
$LlamaZipUrl = "https://github.com/ggml-org/llama.cpp/releases/download/$LlamaBuild/llama-$LlamaBuild-bin-win-cuda-13.5-x64.zip"
$CudartZipUrl = "https://github.com/ggml-org/llama.cpp/releases/download/$LlamaBuild/cudart-llama-bin-win-cuda-13.5-x64.zip"
$ModelUrl = "https://huggingface.co/unsloth/Qwen3.5-2B-GGUF/resolve/main/Qwen3.5-2B-Q4_K_M.gguf"
$Python = Join-Path $Engine ".venv\Scripts\python.exe"
$LogDir = Join-Path $env:TEMP "bib-windows"
$LlamaPort, $EnginePort, $UiPort, $ExecPort = 8080, 8765, 5173, 8081
New-Item -ItemType Directory -Force $LogDir | Out-Null

function Write-Bip([string]$Message) { Write-Host "[bip] $Message" }

function Wait-Http([string]$Url, [string]$Label, [int]$Seconds = 90) {
    $deadline = (Get-Date).AddSeconds($Seconds)
    while ((Get-Date) -lt $deadline) {
        try { Invoke-WebRequest $Url -UseBasicParsing -TimeoutSec 10 | Out-Null; Write-Bip "$Label ready ($Url)"; return $true } catch { Start-Sleep -Milliseconds 400 }
    }
    Write-Bip "ERROR: $Label did not become ready at $Url (logs: $LogDir)"
    return $false
}

function Get-Download([string]$Url, [string]$OutFile) {
    Write-Bip "Downloading $(Split-Path -Leaf $OutFile)..."
    & curl.exe -fL -C - --progress-bar -o "$OutFile.part" $Url
    if ($LASTEXITCODE -ne 0) { throw "Download failed: $Url" }
    Move-Item -Force "$OutFile.part" $OutFile
}

# 1. Python venv (Python 3.12 via uv) with the Windows requirements.
if (-not (Test-Path $Python)) {
    if (-not $Setup) { throw "No venv at engine\.venv. Run once with -Setup." }
    Write-Bip "Creating Python 3.12 venv in engine\.venv..."
    & uv venv --python 3.12 (Join-Path $Engine ".venv")
    & uv pip install --python $Python -r (Join-Path $PSScriptRoot "requirements.txt")
    if ($LASTEXITCODE -ne 0) { throw "pip install failed" }
}

# 2. llama-server (llama.cpp Windows CUDA build, kept outside the repo).
if (-not $LlamaServer) {
    $found = Get-ChildItem $BinCache -Filter llama-server.exe -Recurse -ErrorAction SilentlyContinue |
        Sort-Object LastWriteTime -Descending | Select-Object -First 1
    if ($found) { $LlamaServer = $found.FullName }
}
if (-not $LlamaServer -or -not (Test-Path $LlamaServer)) {
    if (-not $Setup) { throw "llama-server.exe not found under $BinCache. Run with -Setup or pass -LlamaServer." }
    $dest = Join-Path $BinCache "llama-$LlamaBuild"
    New-Item -ItemType Directory -Force (Join-Path $BinCache "dl"), $dest | Out-Null
    $zip = Join-Path $BinCache "dl\llama-cuda.zip"; $cudart = Join-Path $BinCache "dl\cudart.zip"
    if (-not (Test-Path $zip)) { Get-Download $LlamaZipUrl $zip }
    if (-not (Test-Path $cudart)) { Get-Download $CudartZipUrl $cudart }
    Expand-Archive $zip -DestinationPath $dest -Force
    Expand-Archive $cudart -DestinationPath $dest -Force
    $LlamaServer = Join-Path $dest "llama-server.exe"
}

# 3. GGUF model: explicit path (e.g. the Distil-trained model) or the cached Qwen3.5-2B.
if (-not $ModelPath) {
    $ModelPath = Join-Path $ModelCache "Qwen3.5-2B-Q4_K_M.gguf"
    if (-not (Test-Path $ModelPath)) {
        if (-not $Setup) { throw "No model at $ModelPath. Run with -Setup or pass -ModelPath." }
        New-Item -ItemType Directory -Force $ModelCache | Out-Null
        Get-Download $ModelUrl $ModelPath
    }
}
if (-not (Test-Path $ModelPath)) { throw "Model not found: $ModelPath" }

# Distil-trained LoRA on top of the base GGUF (same as start-sample.sh on the Mac).
if ($NoLora) { $LoraPath = "" }
elseif (-not $LoraPath) {
    $cachedLora = Join-Path $ModelCache "bib-distil-qwen35-2b\bib-qwen35-2b-lora-f16.gguf"
    if (Test-Path $cachedLora) { $LoraPath = $cachedLora }
}
if ($LoraPath -and -not (Test-Path $LoraPath)) { throw "LoRA not found: $LoraPath" }

$procs = @()
try {
    # 4. llama-server on 127.0.0.1 with the same flags as start-sample.sh (JSON schema is sent per request).
    $llamaUp = $false
    try { Invoke-WebRequest "http://127.0.0.1:$LlamaPort/health" -UseBasicParsing -TimeoutSec 1 | Out-Null; $llamaUp = $true } catch {}
    if ($llamaUp) {
        Write-Bip "Reusing llama-server already listening on 127.0.0.1:$LlamaPort"
    } else {
        $loraNote = if ($LoraPath) { " + $(Split-Path -Leaf $LoraPath)" } else { "" }
        Write-Bip "Starting llama-server (CUDA) on 127.0.0.1:$LlamaPort with $(Split-Path -Leaf $ModelPath)$loraNote..."
        # Tuned for a hot 8 GB laptop: every layer on the GPU, few CPU threads that sleep
        # instead of spinning (--poll 0), a small host prompt cache (RAM is usually full),
        # and the model unloaded when idle (the next request reloads it in a few seconds).
        $llamaArgs = @("-m", "`"$ModelPath`"", "--host", "127.0.0.1", "--port", "$LlamaPort", "-ngl", "99",
            "--flash-attn", "on", "--offline", "--reasoning", "off", "--reasoning-budget", "0",
            "--parallel", "1", "-c", "$Context", "-t", "$Threads", "-tb", "$Threads", "--poll", "0",
            "--cache-ram", "512")
        if ($LoraPath) { $llamaArgs += @("--lora", "`"$LoraPath`"") }
        if ($IdleSeconds -gt 0) { $llamaArgs += @("--sleep-idle-seconds", "$IdleSeconds") }
        $procs += Start-Process -FilePath $LlamaServer -WindowStyle Hidden -PassThru `
            -RedirectStandardOutput "$LogDir\llama.out.log" -RedirectStandardError "$LogDir\llama.log" `
            -ArgumentList $llamaArgs
        if (-not (Wait-Http "http://127.0.0.1:$LlamaPort/health" "llama-server" 120)) { throw "llama-server failed" }
    }

    # 4b. Executor tier on :8081: the model behind main's Bip 21-tool harness. On the Mac that is
    #     Andrii's Distil Iter 5 MLX model; on Windows any GGUF with tool calling, by default
    #     Qwen3-4B-Instruct-2507 (or the Distil Windows-tuned GGUF when it is passed here).
    if (-not $NoExecutor) {
        # Preference: Distil Windows-tuned LoRA on Qwen3.5-2B, then Qwen3-4B-Instruct-2507.
        $winLora = Join-Path $ModelCache "bip-win-qwen35-2b\bip-win-lora-f16.gguf"
        if (-not $ExecutorLoraPath -and -not $ExecutorModelPath -and (Test-Path $winLora)) {
            $ExecutorLoraPath = $winLora
            $ExecutorModelPath = Join-Path $ModelCache "Qwen3.5-2B-Q4_K_M.gguf"
        }
        if (-not $ExecutorModelPath) {
            $ExecutorModelPath = @("Qwen3-4B-Instruct-2507-Q4_K_M.gguf") |
                ForEach-Object { Join-Path $ModelCache $_ } | Where-Object { Test-Path $_ } | Select-Object -First 1
        }
        $execUp = $false
        try { Invoke-WebRequest "http://127.0.0.1:$ExecPort/health" -UseBasicParsing -TimeoutSec 1 | Out-Null; $execUp = $true } catch {}
        if ($execUp) {
            Write-Bip "Reusing executor llama-server on 127.0.0.1:$ExecPort"
        } elseif ($ExecutorModelPath -and (Test-Path $ExecutorModelPath)) {
            Write-Bip "Starting executor llama-server on 127.0.0.1:$ExecPort with $(Split-Path -Leaf $ExecutorModelPath)$(if ($ExecutorLoraPath) { ' + ' + (Split-Path -Leaf $ExecutorLoraPath) })..."
            $execArgs = @("-m", "`"$ExecutorModelPath`"", "--host", "127.0.0.1", "--port", "$ExecPort", "-ngl", "99",
                "--flash-attn", "on", "--offline", "--jinja", "--reasoning", "off", "--reasoning-budget", "0",
                "--parallel", "1", "-c", "$ExecutorContext", "-t", "$Threads", "-tb", "$Threads", "--poll", "0",
                "--cache-ram", "512", "--alias", "bip-windows")
            if ($ExecutorLoraPath) { $execArgs += @("--lora", "`"$ExecutorLoraPath`"") }
            if ($IdleSeconds -gt 0) { $execArgs += @("--sleep-idle-seconds", "$IdleSeconds") }
            $procs += Start-Process -FilePath $LlamaServer -WindowStyle Hidden -PassThru `
                -RedirectStandardOutput "$LogDir\executor.out.log" -RedirectStandardError "$LogDir\executor.log" `
                -ArgumentList $execArgs
            if (-not (Wait-Http "http://127.0.0.1:$ExecPort/health" "executor llama-server" 120)) { Write-Bip "Executor tier off; the Contract v2 loop handles everything." }
        } else {
            Write-Bip "No executor GGUF in $ModelCache (Qwen3-4B-Instruct-2507-Q4_K_M.gguf); the Contract v2 loop handles everything."
        }
        $env:BIP_WIN_LLM_URL = "http://127.0.0.1:$ExecPort/v1"
    } else {
        $env:PLOV_EXECUTOR = "plov"
    }

    # 5. Engine on 127.0.0.1:8765 (UIA backend is picked automatically on Windows).
    $env:PLOV_LLAMA_URL = "http://127.0.0.1:$LlamaPort"
    $env:PLOV_LLAMA_BIN = $LlamaServer
    $env:PLOV_MODEL_PATH = $ModelPath
    $env:PLOV_MODEL_NAME = [IO.Path]::GetFileNameWithoutExtension($(if ($LoraPath) { $LoraPath } else { $ModelPath }))
    $env:PLOV_AX_BACKEND = "plov-ax"
    if (-not $env:PLOV_VOICE_ENABLED) { $env:PLOV_VOICE_ENABLED = "1" }
    # Gradium is BIP's voice: Realtime (cloud) when GRADIUM_API_KEY is in .env, else Phonon
    # offline when ptts is installed; Windows SAPI is only the last-resort fallback.
    if (-not $env:PLOV_VOICE_MODE) { $env:PLOV_VOICE_MODE = "auto" }
    if (-not $env:BIB_WHISPER_THREADS) { $env:BIB_WHISPER_THREADS = "$Threads" }
    if ($TrainedModelPath) { $env:BIB_TRAINED_MODEL_PATH = $TrainedModelPath }
    Write-Bip "Starting BIP engine on 127.0.0.1:$EnginePort..."
    $procs += Start-Process -FilePath $Python -WindowStyle Hidden -PassThru -WorkingDirectory $Root `
        -RedirectStandardOutput "$LogDir\engine.out.log" -RedirectStandardError "$LogDir\engine.log" `
        -ArgumentList @("-m", "uvicorn", "server:app", "--app-dir", "`"$Engine`"", "--host", "127.0.0.1",
            "--port", "$EnginePort", "--log-level", "warning")
    if (-not (Wait-Http "http://127.0.0.1:$EnginePort/health" "BIP engine" 60)) { throw "engine failed" }

    # 6. buddy-ui dev server, only when its dependencies are installed (-SetupUI runs npm ci once).
    $env:BIB_UI_URL = "http://127.0.0.1:$UiPort/?mode=overlay"
    $needUi = -not $NoUi -and -not (Test-Path (Join-Path $BuddyUi "node_modules"))
    if (($SetupUI -or $Setup) -and $needUi -and (Get-Command npm -ErrorAction SilentlyContinue)) {
        Write-Bip "Installing buddy-ui dependencies (npm ci, one time)..."
        Push-Location $BuddyUi
        try { & npm ci --no-audit --no-fund; if ($LASTEXITCODE -ne 0) { throw "npm ci failed" } } finally { Pop-Location }
    }
    if (-not $NoUi -and (Test-Path (Join-Path $BuddyUi "node_modules"))) {
        Write-Bip "Starting buddy-ui on 127.0.0.1:$UiPort..."
        $procs += Start-Process -FilePath "cmd.exe" -WindowStyle Hidden -PassThru -WorkingDirectory $BuddyUi `
            -RedirectStandardOutput "$LogDir\buddy-ui.log" -RedirectStandardError "$LogDir\buddy-ui.err.log" `
            -ArgumentList @("/c", "npm", "run", "dev", "--", "--host", "127.0.0.1", "--port", "$UiPort", "--strictPort")
        Wait-Http "http://127.0.0.1:$UiPort" "buddy-ui" 40 | Out-Null
    } else {
        Write-Bip "buddy-ui not installed; using the built-in panel. Run once with -SetupUI (npm ci in buddy-ui) for the full buddy UI."
    }

    Write-Host ""
    Write-Host "  BIP ON WINDOWS - 100% LOCAL ON 127.0.0.1"
    Write-Host "  Model:   http://127.0.0.1:$LlamaPort  ($(Split-Path -Leaf $ModelPath)$(if ($LoraPath) { ' + Distil LoRA' }), CUDA)"
    if ($env:BIP_WIN_LLM_URL -and $ExecutorModelPath) { Write-Host "  Executor: http://127.0.0.1:$ExecPort  ($(Split-Path -Leaf $ExecutorModelPath), Bip 21-tool harness)" }
    Write-Host "  Engine:  http://127.0.0.1:$EnginePort/api/health"
    Write-Host "  Talk:    hold Ctrl+Alt+Space, ask, release. Logs: $LogDir"
    Write-Host ""

    if ($NoShell) {
        Write-Bip "Services running (-NoShell). Press Ctrl+C to stop."
        while ($true) { Start-Sleep -Seconds 3600 }
    }
    # 7. Windows shell in the foreground; closing it stops everything.
    & $Python (Join-Path $PSScriptRoot "bib_windows.py")
} finally {
    Write-Bip "Stopping local services..."
    foreach ($p in $procs) {
        if ($p -and -not $p.HasExited) { & taskkill.exe /PID $p.Id /T /F | Out-Null }
    }
}
