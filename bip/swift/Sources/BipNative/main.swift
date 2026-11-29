import BipNativeCore
import Darwin
import Foundation

/// Entrypoint for the signed `BipNative` daemon / Spotlight App inside `/Applications/Bip.app`.
///
/// Modes:
///   - CLI / stage mode (`--socket <path>`, `--health`, `--snapshot`, `--version`, `--daemon-only`):
///     Runs ONLY the headless `BipNative` UDS daemon or one-shot CLI query (used by `run_bip_stage.sh`).
///   - Spotlight / Finder App mode (default when launched with no CLI flags or `--app`, ignoring macOS `-psn_*`):
///     1. Acquires single-instance `flock` lock at `~/Library/Caches/Bip/bip.lock` (prevents duplicates).
///     2. Starts its own `UDSServer` on `~/Library/Caches/Bip/native.sock` (preserving `BipDevSign` TCC grants).
///     3. Spawns `core.daemon` (Auto Online/Offline + highest-ranked Distil MLX model) and `BipOverlay` once `ui.sock` is ready.
///     4. Cleanly tears down all children on `Quit Bip` (when `core.daemon` exits) or SIGINT/SIGTERM with zero zombies.
@main
struct BipNativeMain {
    static func main() {
        // Ignore macOS LaunchServices process serial number flags (`-psn_0_...`)
        let rawArgs = Array(CommandLine.arguments.dropFirst())
        let args = rawArgs.filter { !$0.hasPrefix("-psn_") }

        if args.contains("--version") {
            print("BipNative 1.0.0 (macOS26Available=\(TCCHealthChecker.isMacOS26Available()))")
            return
        }

        let powerGuard = PowerGuard()
        let networkMonitor = NetworkMonitor()
        let axReader = AXReader()

        if args.contains("--health") {
            powerGuard.begin()
            networkMonitor.start()
            usleep(60_000)
            let health = TCCHealthChecker.currentHealth(powerGuard: powerGuard, networkMonitor: networkMonitor)
            if let data = try? JSONEncoder().encode(health), let json = String(data: data, encoding: .utf8) {
                print(json)
            }
            networkMonitor.stop()
            powerGuard.end()
            return
        }

        if args.contains("--snapshot") {
            let snap = axReader.captureSnapshot()
            if let data = try? JSONEncoder().encode(snap), let json = String(data: data, encoding: .utf8) {
                print(json)
            }
            return
        }

        let explicitSocket = args.contains("--socket")
        let daemonOnly = args.contains("--daemon-only")
        let appMode = args.contains("--app") || (!explicitSocket && !daemonOnly)

        var socketPath = UDSServer.defaultSocketPath
        if let idx = args.firstIndex(of: "--socket"), idx + 1 < args.count {
            socketPath = args[idx + 1]
        }

        let instanceLock: SingleInstanceLock?
        if appMode {
            let lockPath = (NSHomeDirectory() as NSString).appendingPathComponent("Library/Caches/Bip/bip.lock")
            guard let acquired = SingleInstanceLock.acquire(path: lockPath) else {
                fputs("Bip is already running (lock held at \(lockPath)); exiting duplicate launch.\n", stderr)
                exit(0)
            }
            instanceLock = acquired
        } else {
            instanceLock = nil
        }

        powerGuard.begin()

        // Box server reference for timer/network event forwarding
        let serverBox = ServerRefBox()

        let timerManager = TimerManager(playSoundOnComplete: true) { event in
            serverBox.get()?.broadcastEvent(event)
        }
        let macActions = MacActions(axReader: axReader, timerManager: timerManager)
        let server = UDSServer(
            socketPath: socketPath,
            axReader: axReader,
            macActions: macActions,
            powerGuard: powerGuard,
            networkMonitor: networkMonitor
        )
        serverBox.set(server)

        networkMonitor.start { state in
            serverBox.get()?.broadcastEvent(state)
        }

        do {
            try server.start()
            fputs("BipNative listening on \(socketPath) (macOS26=\(TCCHealthChecker.isMacOS26Available()), appMode=\(appMode))\n", stderr)
        } catch {
            fputs("BipNative failed to start UDS server: \(error.localizedDescription)\n", stderr)
            networkMonitor.stop()
            powerGuard.end()
            instanceLock?.release()
            exit(1)
        }

        let supervisor: AppStackSupervisor? = appMode ? AppStackSupervisor(nativeSocketPath: socketPath) : nil

        // Graceful SIGINT / SIGTERM shutdown
        signal(SIGINT, SIG_IGN)
        signal(SIGTERM, SIG_IGN)
        let sigQueue = DispatchQueue(label: "dev.plovhack.bip.signals")
        let shutdownFlag = ShutdownOnce()
        let stopHandler: @Sendable () -> Void = {
            guard shutdownFlag.begin() else { return }
            fputs("BipNative shutting down...\n", stderr)
            supervisor?.stopAll()
            timerManager.cancelAll()
            server.stop()
            networkMonitor.stop()
            powerGuard.end()
            instanceLock?.release()
            exit(0)
        }

        let sigInt = DispatchSource.makeSignalSource(signal: SIGINT, queue: sigQueue)
        sigInt.setEventHandler(handler: stopHandler)
        sigInt.resume()

        let sigTerm = DispatchSource.makeSignalSource(signal: SIGTERM, queue: sigQueue)
        sigTerm.setEventHandler(handler: stopHandler)
        sigTerm.resume()

        if let supervisor {
            supervisor.start(onStackExit: stopHandler)
        }

        // Keep process alive using AppKit-compatible RunLoop for NSWorkspace / NSSound
        RunLoop.main.run()
    }
}

private final class ShutdownOnce: @unchecked Sendable {
    private let lock = NSLock()
    private var started = false
    func begin() -> Bool {
        lock.lock()
        defer { lock.unlock() }
        if started { return false }
        started = true
        return true
    }
}

private final class SingleInstanceLock: @unchecked Sendable {
    private let fd: Int32

    private init(fd: Int32) {
        self.fd = fd
    }

    static func acquire(path: String) -> SingleInstanceLock? {
        let dir = (path as NSString).deletingLastPathComponent
        try? FileManager.default.createDirectory(atPath: dir, withIntermediateDirectories: true)
        let fd = open(path, O_CREAT | O_RDWR, 0o600)
        guard fd >= 0 else { return nil }
        if flock(fd, LOCK_EX | LOCK_NB) != 0 {
            close(fd)
            return nil
        }
        let pidStr = "\(getpid())\n"
        ftruncate(fd, 0)
        _ = pidStr.withCString { ptr in
            write(fd, ptr, strlen(ptr))
        }
        return SingleInstanceLock(fd: fd)
    }

    func release() {
        flock(fd, LOCK_UN)
        close(fd)
    }
}

/// Supervises `core.daemon` and `BipOverlay` when `/Applications/Bip.app` is launched from Spotlight.
private final class AppStackSupervisor: @unchecked Sendable {
    private let nativeSocketPath: String
    private let lock = NSLock()
    private var daemonProcess: Process?
    private var overlayProcess: Process?
    private var stopping = false

    init(nativeSocketPath: String) {
        self.nativeSocketPath = nativeSocketPath
    }

    func start(onStackExit: @escaping @Sendable () -> Void) {
        DispatchQueue.global(qos: .userInitiated).async { [weak self] in
            self?.launchStack(onStackExit: onStackExit)
        }
    }

    func stopAll() {
        let procs: [Process]
        lock.lock()
        stopping = true
        procs = [overlayProcess, daemonProcess].compactMap { $0 }
        overlayProcess = nil
        daemonProcess = nil
        lock.unlock()

        for proc in procs where proc.isRunning {
            proc.terminate()
        }
        let deadline = Date().addingTimeInterval(1.5)
        while Date() < deadline && procs.contains(where: { $0.isRunning }) {
            usleep(50_000)
        }
        for proc in procs where proc.isRunning {
            kill(proc.processIdentifier, SIGKILL)
        }
    }

    private func isStopping() -> Bool {
        lock.lock()
        defer { lock.unlock() }
        return stopping
    }

    private func validatedUserOwnedDirectory(_ rawPath: String) -> String? {
        guard !rawPath.isEmpty, !rawPath.contains("\0") else { return nil }
        let components = rawPath.split(separator: "/")
        if components.contains("..") { return nil }
        let expanded = (rawPath as NSString).expandingTildeInPath
        let homeURL = URL(fileURLWithPath: NSHomeDirectory()).standardizedFileURL.resolvingSymlinksInPath()
        let resolvedURL = URL(fileURLWithPath: expanded).standardizedFileURL.resolvingSymlinksInPath()
        let homePrefix = homeURL.path.hasSuffix("/") ? homeURL.path : homeURL.path + "/"
        guard resolvedURL.path == homeURL.path || resolvedURL.path.hasPrefix(homePrefix) else {
            return nil
        }
        var isDir: ObjCBool = false
        guard FileManager.default.fileExists(atPath: resolvedURL.path, isDirectory: &isDir), isDir.boolValue else {
            return nil
        }
        var st = stat()
        guard stat(resolvedURL.path, &st) == 0, st.st_uid == getuid() else {
            return nil
        }
        return resolvedURL.path
    }

    private func resolveBipRoot() -> String {
        if let envRoot = ProcessInfo.processInfo.environment["BIP_ROOT"],
           let validated = validatedUserOwnedDirectory(envRoot)
        {
            return validated
        }
        if let plistRoot = Bundle.main.object(forInfoDictionaryKey: "BipProjectRoot") as? String,
           let validated = validatedUserOwnedDirectory(plistRoot)
        {
            return validated
        }
        return (NSHomeDirectory() as NSString).appendingPathComponent("Projects/bip")
    }

    private func discoverBestModel(bipRoot: String) -> String? {
        let env = ProcessInfo.processInfo.environment
        for envKey in ["BIP_MODEL_DIR", "BIP_MODEL_PATH"] {
            if let envModel = env[envKey],
               let validated = validatedUserOwnedDirectory(envModel)
            {
                return validated
            }
        }
        let candidates = [
            "models/distil_iter5_qwen35_2b/mlx/q8-g64",
            "models/distil_iter3_qwen35_2b/mlx/q8-g64",
            "models/distil_iter3_qwen35_4b/mlx/q8-g64",
            "models/distil_iter3_qwen3_1_7b/mlx/q8-g64",
            "models/distil_iter2_qwen35_2b/mlx/q8-g64",
            "models/distil_iter2_qwen3_1_7b/mlx/q8-g64",
            "models/distil_iter1_qwen3_1_7b/mlx/q8-g64",
            "models/distil_iter3_qwen35_2b/mlx/q4-g64",
            "models/distil_iter2_qwen35_2b/mlx/q4-g64",
        ]
        let fm = FileManager.default
        for rel in candidates {
            let dir = (bipRoot as NSString).appendingPathComponent(rel)
            let cfg = (dir as NSString).appendingPathComponent("config.json")
            if fm.fileExists(atPath: cfg) {
                return dir
            }
        }
        return nil
    }

    private func openLogHandle(path: String) -> FileHandle? {
        let fm = FileManager.default
        let dir = (path as NSString).deletingLastPathComponent
        try? fm.createDirectory(atPath: dir, withIntermediateDirectories: true)
        if !fm.fileExists(atPath: path) {
            fm.createFile(atPath: path, contents: nil)
        }
        let handle = FileHandle(forWritingAtPath: path)
        _ = try? handle?.seekToEnd()
        return handle
    }

    private func launchStack(onStackExit: @escaping @Sendable () -> Void) {
        let fm = FileManager.default
        let bipRoot = resolveBipRoot()
        let cacheDir = (NSHomeDirectory() as NSString).appendingPathComponent("Library/Caches/Bip")
        try? fm.createDirectory(atPath: cacheDir, withIntermediateDirectories: true)

        let uiSock = (cacheDir as NSString).appendingPathComponent("ui.sock")
        let daemonLogPath = (cacheDir as NSString).appendingPathComponent("daemon.log")
        let overlayLogPath = (cacheDir as NSString).appendingPathComponent("overlay.log")
        let traceLogPath = (bipRoot as NSString).appendingPathComponent("runs/live_traces.jsonl")
        let venvPy = (bipRoot as NSString).appendingPathComponent(".venv/bin/python")
        let overlayBin = (bipRoot as NSString).appendingPathComponent("overlay/.build/release/BipOverlay")

        guard fm.isExecutableFile(atPath: venvPy) else {
            fputs("Bip.app: missing Python venv at \(venvPy)\n", stderr)
            onStackExit()
            return
        }

        unlink(uiSock)

        var env = ProcessInfo.processInfo.environment
        let home = NSHomeDirectory()
        let basePath = env["PATH"] ?? "/usr/bin:/bin:/usr/sbin:/sbin"
        env["PATH"] = "/opt/homebrew/bin:\(home)/.local/bin:\(basePath)"
        env["PYTHONUNBUFFERED"] = "1"
        env["HF_HUB_OFFLINE"] = "1"
        env["TRANSFORMERS_OFFLINE"] = "1"
        env["BIP_ROOT"] = bipRoot
        env["BIP_NATIVE_SOCK"] = nativeSocketPath
        env["BIP_NATIVE_SOCKET"] = nativeSocketPath
        env["BIP_TRACE_LOG"] = traceLogPath
        let voiceID = env["BIP_VOICE_ID"] ?? "CUBXfiuKCI89YAL4"
        env["BIP_VOICE_ID"] = voiceID
        let voiceEmb = (bipRoot as NSString).appendingPathComponent("models/voices/\(voiceID).safetensors")
        if env["BIP_PTTS_VOICE_PATH"] == nil, fm.fileExists(atPath: voiceEmb) {
            env["BIP_PTTS_VOICE_PATH"] = voiceEmb
        }

        var daemonArgs = [
            "-m", "core.daemon",
            "--socket", uiSock,
            "--native-socket", nativeSocketPath,
        ]
        if let modelPath = discoverBestModel(bipRoot: bipRoot) {
            env["BIP_MODEL_PATH"] = modelPath
            daemonArgs.append(contentsOf: ["--model", modelPath])
        }
        // Whitelisted pass-through (e.g. --no-mic --no-tts for unattended QA deploys); see DaemonFlags.
        daemonArgs.append(contentsOf: DaemonFlags.parse(env[DaemonFlags.environmentKey]))

        // TCC truth at every launch: a child of Bip.app shares the daemon's responsible process, so this
        // `[tcc] {...}` line in daemon.log is the daemon's own Accessibility / event-posting / capture state.
        let preflight = Process()
        preflight.executableURL = URL(fileURLWithPath: venvPy)
        preflight.currentDirectoryURL = URL(fileURLWithPath: bipRoot)
        preflight.arguments = ["-m", "core.tcc_preflight"]
        preflight.environment = env
        preflight.standardInput = FileHandle.nullDevice
        if let pfLog = openLogHandle(path: daemonLogPath) {
            preflight.standardOutput = pfLog
            preflight.standardError = pfLog
        }
        if (try? preflight.run()) != nil {
            let pfDeadline = Date().addingTimeInterval(5.0)
            while preflight.isRunning && Date() < pfDeadline { usleep(20_000) }
            if preflight.isRunning { preflight.terminate() }
        }

        let daemon = Process()
        daemon.executableURL = URL(fileURLWithPath: venvPy)
        daemon.currentDirectoryURL = URL(fileURLWithPath: bipRoot)
        daemon.arguments = daemonArgs
        daemon.environment = env
        daemon.standardInput = FileHandle.nullDevice
        if let logHandle = openLogHandle(path: daemonLogPath) {
            daemon.standardOutput = logHandle
            daemon.standardError = logHandle
        }
        daemon.terminationHandler = { [weak self] _ in
            guard let self else { return }
            if !self.isStopping() {
                onStackExit()
            }
        }

        do {
            try daemon.run()
        } catch {
            fputs("Bip.app: failed to start core.daemon: \(error.localizedDescription)\n", stderr)
            onStackExit()
            return
        }

        lock.lock()
        daemonProcess = daemon
        lock.unlock()

        // Wait up to 30s for ui.sock to appear before attaching BipOverlay.
        let deadline = Date().addingTimeInterval(30.0)
        while Date() < deadline && !isStopping() && daemon.isRunning {
            if fm.fileExists(atPath: uiSock) {
                break
            }
            usleep(50_000)
        }

        guard !isStopping(), daemon.isRunning, fm.fileExists(atPath: uiSock) else {
            return
        }
        guard fm.isExecutableFile(atPath: overlayBin) else {
            fputs("Bip.app: missing BipOverlay binary at \(overlayBin)\n", stderr)
            return
        }

        let overlay = Process()
        overlay.executableURL = URL(fileURLWithPath: overlayBin)
        overlay.currentDirectoryURL = URL(fileURLWithPath: bipRoot)
        overlay.arguments = ["--socket", uiSock]
        overlay.environment = env
        overlay.standardInput = FileHandle.nullDevice
        if let ovLog = openLogHandle(path: overlayLogPath) {
            overlay.standardOutput = ovLog
            overlay.standardError = ovLog
        }
        overlay.terminationHandler = { [weak self] proc in
            guard let self else { return }
            if !self.isStopping() && proc.terminationStatus == 0 {
                onStackExit()
            }
        }

        do {
            try overlay.run()
            lock.lock()
            overlayProcess = overlay
            lock.unlock()
        } catch {
            fputs("Bip.app: failed to start BipOverlay: \(error.localizedDescription)\n", stderr)
        }
    }
}

private final class ServerRefBox: @unchecked Sendable {
    private let lock = NSLock()
    private weak var server: UDSServer?
    func set(_ s: UDSServer) {
        lock.lock()
        server = s
        lock.unlock()
    }
    func get() -> UDSServer? {
        lock.lock()
        defer { lock.unlock() }
        return server
    }
}
