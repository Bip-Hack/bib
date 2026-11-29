import Darwin
import Dispatch
import Foundation

// Native Mach-O CFBundleExecutable for /Applications/Bip.app.
//
// Two operating modes:
//   1. CLI pass-through (any non-LaunchServices arg such as --socket, --health, --snapshot):
//      Immediately execv() sibling Contents/MacOS/BipNative with the exact original argv so
//      run_bip_stage.sh, verify_mbp_live.py, and all existing CLI tooling work identically.
//   2. Spotlight / Applications launch (zero real CLI args):
//      Acquires single-instance flock lock, cleans stale sockets, discovers the highest-ranked
//      Distil Q8 MLX model, spawns & supervises BipNative -> core.daemon (Auto Online/Offline)
//      -> BipOverlay, and tears down all children cleanly with zero zombies on Quit or signal.

final class LauncherLogger: @unchecked Sendable {
    private let lock = NSLock()
    private let fileHandle: FileHandle?
    private let formatter: ISO8601DateFormatter

    init(logURL: URL) {
        let fm = FileManager.default
        if !fm.fileExists(atPath: logURL.path) {
            fm.createFile(atPath: logURL.path, contents: nil, attributes: [.posixPermissions: 0o600])
        }
        let handle = try? FileHandle(forWritingTo: logURL)
        _ = try? handle?.seekToEnd()
        self.fileHandle = handle
        let fmt = ISO8601DateFormatter()
        fmt.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        self.formatter = fmt
    }

    func log(_ message: String) {
        let ts = formatter.string(from: Date())
        let line = "[\(ts)] [launcher] \(message)\n"
        lock.lock()
        defer { lock.unlock() }
        if let data = line.data(using: .utf8), let fh = fileHandle {
            try? fh.write(contentsOf: data)
        }
    }
}

final class BipSupervisor: @unchecked Sendable {
    private let lock = NSLock()
    private var shuttingDown = false
    private var overlayProc: Process?
    private var daemonProc: Process?
    private var nativeProc: Process?
    private let uiSockPath: String
    private let nativeSockPath: String
    private let lockFilePath: String
    private let lockFd: Int32
    private let logger: LauncherLogger
    private var signalSources: [DispatchSourceSignal] = []

    init(
        uiSockPath: String,
        nativeSockPath: String,
        lockFilePath: String,
        lockFd: Int32,
        logger: LauncherLogger
    ) {
        self.uiSockPath = uiSockPath
        self.nativeSockPath = nativeSockPath
        self.lockFilePath = lockFilePath
        self.lockFd = lockFd
        self.logger = logger
    }

    func register(native: Process?, daemon: Process?, overlay: Process?) {
        lock.lock()
        if let native { self.nativeProc = native }
        if let daemon { self.daemonProc = daemon }
        if let overlay { self.overlayProc = overlay }
        lock.unlock()
    }

    func installSignalHandlers() {
        signal(SIGINT, SIG_IGN)
        signal(SIGTERM, SIG_IGN)
        let queue = DispatchQueue(label: "dev.plovhack.bip.launcher.signals")
        for sig in [SIGINT, SIGTERM] {
            let src = DispatchSource.makeSignalSource(signal: sig, queue: queue)
            src.setEventHandler { [weak self] in
                let name = sig == SIGINT ? "SIGINT" : "SIGTERM"
                self?.shutdown(reason: "Received \(name)", exitCode: 0)
            }
            src.resume()
            lock.lock()
            signalSources.append(src)
            lock.unlock()
        }
    }

    func shutdown(reason: String, exitCode: Int32) -> Never {
        lock.lock()
        if shuttingDown {
            lock.unlock()
            // Another thread is already performing teardown; wait briefly then exit.
            Thread.sleep(forTimeInterval: 3.0)
            Foundation.exit(exitCode)
        }
        shuttingDown = true
        let procs: [(String, Process?)] = [
            ("BipOverlay", overlayProc),
            ("core.daemon", daemonProc),
            ("BipNative", nativeProc),
        ]
        lock.unlock()

        logger.log("Shutting down (\(reason))...")

        // 1. Graceful SIGTERM to all running children
        for (label, procOpt) in procs {
            guard let proc = procOpt, proc.isRunning else { continue }
            let pid = proc.processIdentifier
            if pid > 0 {
                logger.log("Sending SIGTERM to \(label) (pid=\(pid))")
                _ = kill(pid, SIGTERM)
            }
        }

        // 2. Wait up to 2.0 s for clean exit
        let deadline = Date().addingTimeInterval(2.0)
        while Date() < deadline {
            let anyAlive = procs.contains { _, procOpt in
                guard let proc = procOpt else { return false }
                return proc.isRunning
            }
            if !anyAlive {
                break
            }
            Thread.sleep(forTimeInterval: 0.05)
        }

        // 3. Force SIGKILL any remaining child after 2.0 s grace period
        for (label, procOpt) in procs {
            guard let proc = procOpt, proc.isRunning else { continue }
            let pid = proc.processIdentifier
            if pid > 0 {
                logger.log("Force-stopping \(label) with SIGKILL (pid=\(pid))")
                _ = kill(pid, SIGKILL)
            }
        }
        for (_, procOpt) in procs {
            if let proc = procOpt, proc.isRunning {
                proc.waitUntilExit()
            }
        }

        // 4. Remove sockets & single-instance lock cleanly
        removeIfExists(uiSockPath)
        removeIfExists(nativeSockPath)
        _ = flock(lockFd, LOCK_UN)
        _ = close(lockFd)
        removeIfExists(lockFilePath)

        logger.log("Shutdown complete (exitCode=\(exitCode)).")
        Foundation.exit(exitCode)
    }
}

private func resolveExecutableURL() -> URL {
    if let url = Bundle.main.executableURL {
        return url.resolvingSymlinksInPath()
    }
    return URL(fileURLWithPath: CommandLine.arguments[0]).resolvingSymlinksInPath()
}

private func execSiblingBipNative(executableURL: URL, realArgs: [String]) -> Never {
    let macosDir = executableURL.deletingLastPathComponent()
    let nativeURL = macosDir.appendingPathComponent("BipNative")
    let nativePath = nativeURL.path

    guard FileManager.default.isExecutableFile(atPath: nativePath) else {
        let msg = "BipLauncher ERROR: sibling BipNative not found at \(nativePath)\n"
        if let data = msg.data(using: .utf8) {
            FileHandle.standardError.write(data)
        }
        Foundation.exit(127)
    }

    var argvStrings = [nativePath]
    argvStrings.append(contentsOf: realArgs)
    var cArgs: [UnsafeMutablePointer<CChar>?] = argvStrings.map { strdup($0) }
    cArgs.append(nil)

    execv(nativePath, &cArgs)

    let errCode = errno
    let errMsg = String(cString: strerror(errCode))
    let msg = "BipLauncher ERROR: execv(\(nativePath)) failed: \(errMsg)\n"
    if let data = msg.data(using: .utf8) {
        FileHandle.standardError.write(data)
    }
    for ptr in cArgs {
        if let ptr { free(ptr) }
    }
    Foundation.exit(127)
}

private func ensurePrivateDirectory(_ url: URL) throws {
    let fm = FileManager.default
    if !fm.fileExists(atPath: url.path) {
        try fm.createDirectory(at: url, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
    } else {
        try? fm.setAttributes([.posixPermissions: 0o700], ofItemAtPath: url.path)
    }
}

private func removeIfExists(_ path: String) {
    let fm = FileManager.default
    if fm.fileExists(atPath: path) {
        try? fm.removeItem(atPath: path)
    }
}

private func isUnixSocket(_ path: String) -> Bool {
    var st = stat()
    if lstat(path, &st) != 0 {
        return false
    }
    return (st.st_mode & S_IFMT) == S_IFSOCK
}

private func openLogHandle(url: URL, header: String) -> FileHandle {
    let fm = FileManager.default
    if !fm.fileExists(atPath: url.path) {
        fm.createFile(atPath: url.path, contents: nil, attributes: [.posixPermissions: 0o600])
    }
    guard let handle = try? FileHandle(forWritingTo: url) else {
        return FileHandle.nullDevice
    }
    _ = try? handle.seekToEnd()
    let fmt = ISO8601DateFormatter()
    fmt.formatOptions = [.withInternetDateTime]
    let banner = "\n=== \(header) [\(fmt.string(from: Date()))] ===\n"
    if let data = banner.data(using: .utf8) {
        try? handle.write(contentsOf: data)
    }
    return handle
}

private func acquireSingleInstanceLock(lockPath: String, logger: LauncherLogger) -> Int32? {
    let fd = open(lockPath, O_CREAT | O_RDWR, mode_t(0o600))
    if fd < 0 {
        logger.log("ERROR: Could not open lock file \(lockPath): \(String(cString: strerror(errno)))")
        return nil
    }

    if flock(fd, LOCK_EX | LOCK_NB) != 0 {
        var buf = [CChar](repeating: 0, count: 64)
        _ = lseek(fd, 0, SEEK_SET)
        let n = read(fd, &buf, buf.count - 1)
        let pidStr = n > 0 ? String(cString: buf).trimmingCharacters(in: .whitespacesAndNewlines) : "unknown"
        if let pidVal = Int32(pidStr), pidVal > 0, kill(pidVal, 0) == 0 {
            logger.log("Another Bip instance is already running (pid=\(pidVal)); exiting cleanly.")
        } else {
            logger.log("Lock file \(lockPath) is held by another active process (pid=\(pidStr)); exiting cleanly.")
        }
        _ = close(fd)
        return nil
    }

    _ = ftruncate(fd, 0)
    _ = lseek(fd, 0, SEEK_SET)
    let pidText = "\(getpid())\n"
    _ = pidText.withCString { cstr in
        write(fd, cstr, strlen(cstr))
    }
    _ = fsync(fd)
    return fd
}

private func validateSafeOwnedPath(_ rawPath: String, homeDir: URL, requireDirectory: Bool) -> URL? {
    let trimmed = rawPath.trimmingCharacters(in: .whitespacesAndNewlines)
    guard !trimmed.isEmpty, !trimmed.contains("\0") else {
        return nil
    }
    let expanded = (trimmed as NSString).expandingTildeInPath
    if (trimmed as NSString).pathComponents.contains("..") || (expanded as NSString).pathComponents.contains("..") {
        return nil
    }
    let resolved = URL(fileURLWithPath: expanded).standardizedFileURL.resolvingSymlinksInPath()
    let canonicalHome = homeDir.standardizedFileURL.resolvingSymlinksInPath().path
    guard resolved.path == canonicalHome || resolved.path.hasPrefix(canonicalHome + "/") else {
        return nil
    }
    var st = stat()
    guard stat(resolved.path, &st) == 0, st.st_uid == getuid() else {
        return nil
    }
    if requireDirectory && (st.st_mode & S_IFMT) != S_IFDIR {
        return nil
    }
    return resolved
}

private func isSafeIdentifier(_ raw: String) -> Bool {
    guard !raw.isEmpty, raw.count <= 64 else { return false }
    let scalars = Array(raw.unicodeScalars)
    guard let first = scalars.first,
          (first >= "A" && first <= "Z") || (first >= "a" && first <= "z") || (first >= "0" && first <= "9") else {
        return false
    }
    for s in scalars {
        let ok = (s >= "A" && s <= "Z")
            || (s >= "a" && s <= "z")
            || (s >= "0" && s <= "9")
            || s == "." || s == "_" || s == "-"
        if !ok { return false }
    }
    return true
}

private func locateBipRoot(executableURL: URL, homeDir: URL, env: [String: String]) -> URL? {
    let fm = FileManager.default
    var candidates: [URL] = []

    if let envRoot = env["BIP_ROOT"]?.trimmingCharacters(in: .whitespacesAndNewlines), !envRoot.isEmpty {
        if let safeEnvRoot = validateSafeOwnedPath(envRoot, homeDir: homeDir, requireDirectory: true) {
            candidates.append(safeEnvRoot)
        }
    }

    let contentsDir = executableURL.deletingLastPathComponent().deletingLastPathComponent()
    let rootTxtURL = contentsDir.appendingPathComponent("Resources/bip_root.txt")
    if let rawTxt = try? String(contentsOf: rootTxtURL, encoding: .utf8) {
        let trimmed = rawTxt.trimmingCharacters(in: .whitespacesAndNewlines)
        if !trimmed.isEmpty, let safeTxtRoot = validateSafeOwnedPath(trimmed, homeDir: homeDir, requireDirectory: true) {
            candidates.append(safeTxtRoot)
        }
    }

    if let defaultRoot = validateSafeOwnedPath(homeDir.appendingPathComponent("Projects/bip").path, homeDir: homeDir, requireDirectory: true) {
        candidates.append(defaultRoot)
    }

    for cand in candidates {
        let pyPath = cand.appendingPathComponent(".venv/bin/python").path
        let daemonPath = cand.appendingPathComponent("core/daemon.py").path
        if fm.isExecutableFile(atPath: pyPath) && fm.fileExists(atPath: daemonPath) {
            return cand
        }
    }
    return nil
}

private func discoverBestDistilModel(bipRoot: URL, homeDir: URL, env: [String: String]) -> String? {
    let fm = FileManager.default
    for envKey in ["BIP_MODEL_DIR", "BIP_MODEL_PATH"] {
        if let override = env[envKey]?.trimmingCharacters(in: .whitespacesAndNewlines), !override.isEmpty {
            if let safeModel = validateSafeOwnedPath(override, homeDir: homeDir, requireDirectory: false),
               fm.fileExists(atPath: safeModel.path) {
                return safeModel.path
            }
        }
    }

    let modelsDir = bipRoot.appendingPathComponent("models")
    let candidates = [
        "distil_iter5_qwen35_2b/mlx/q8-g64",
        "distil_iter3_qwen35_2b/mlx/q8-g64",
        "distil_iter3_qwen35_4b/mlx/q8-g64",
        "distil_iter3_qwen3_1_7b/mlx/q8-g64",
        "distil_iter2_qwen35_2b/mlx/q8-g64",
        "distil_iter2_qwen3_1_7b/mlx/q8-g64",
        "distil_iter1_qwen3_1_7b/mlx/q8-g64",
        "distil_iter3_qwen35_2b/mlx/q4-g64",
        "distil_iter3_qwen35_4b/mlx/q4-g64",
        "distil_iter3_qwen3_1_7b/mlx/q4-g64",
        "distil_iter2_qwen35_2b/mlx/q4-g64",
        "distil_iter2_qwen3_1_7b/mlx/q4-g64",
        "distil_iter1_qwen3_1_7b/mlx/q4-g64",
    ]
    for rel in candidates {
        let modelURL = modelsDir.appendingPathComponent(rel)
        let configURL = modelURL.appendingPathComponent("config.json")
        if fm.fileExists(atPath: configURL.path) {
            return modelURL.path
        }
    }
    return nil
}

private func waitForSocket(_ path: String, process: Process, timeoutSec: Double) -> Bool {
    let deadline = Date().addingTimeInterval(timeoutSec)
    while Date() < deadline {
        if !process.isRunning {
            return false
        }
        if isUnixSocket(path) {
            return true
        }
        Thread.sleep(forTimeInterval: 0.05)
    }
    return isUnixSocket(path) && process.isRunning
}

// ============================================================================
// Entrypoint
// ============================================================================

let executableURL = resolveExecutableURL()
let rawArgs = Array(CommandLine.arguments.dropFirst())
let realArgs = rawArgs.filter { !$0.hasPrefix("-psn_") }

// 1. Backward-compatible CLI pass-through to sibling BipNative
if !realArgs.isEmpty {
    execSiblingBipNative(executableURL: executableURL, realArgs: realArgs)
}

// 2. Standalone Spotlight / Applications launch mode
let homeDir = FileManager.default.homeDirectoryForCurrentUser
let logsDir = homeDir.appendingPathComponent("Library/Logs/Bip")
let cacheDir = homeDir.appendingPathComponent("Library/Caches/Bip")

do {
    try ensurePrivateDirectory(logsDir)
    try ensurePrivateDirectory(cacheDir)
} catch {
    fputs("BipLauncher ERROR: failed to create Bip runtime directories: \(error)\n", stderr)
    Foundation.exit(1)
}

let logger = LauncherLogger(logURL: logsDir.appendingPathComponent("launcher.log"))
logger.log("BipLauncher starting in Spotlight / Applications mode (pid=\(getpid()))")

let lockFilePath = cacheDir.appendingPathComponent("bip_app.lock").path
guard let lockFd = acquireSingleInstanceLock(lockPath: lockFilePath, logger: logger) else {
    Foundation.exit(0)
}

let macosDir = executableURL.deletingLastPathComponent()
let nativeBinURL = macosDir.appendingPathComponent("BipNative")
let overlayBinURL = macosDir.appendingPathComponent("BipOverlay")
let nativeSockPath = cacheDir.appendingPathComponent("native.sock").path
let uiSockPath = cacheDir.appendingPathComponent("ui.sock").path

let supervisor = BipSupervisor(
    uiSockPath: uiSockPath,
    nativeSockPath: nativeSockPath,
    lockFilePath: lockFilePath,
    lockFd: lockFd,
    logger: logger
)
supervisor.installSignalHandlers()

let fm = FileManager.default
guard fm.isExecutableFile(atPath: nativeBinURL.path) else {
    supervisor.shutdown(reason: "Missing BipNative binary at \(nativeBinURL.path)", exitCode: 1)
}
guard fm.isExecutableFile(atPath: overlayBinURL.path) else {
    supervisor.shutdown(reason: "Missing BipOverlay binary at \(overlayBinURL.path)", exitCode: 1)
}

let baseEnv = ProcessInfo.processInfo.environment
guard let bipRoot = locateBipRoot(executableURL: executableURL, homeDir: homeDir, env: baseEnv) else {
    supervisor.shutdown(reason: "Could not locate Bip repo root (.venv/bin/python + core/daemon.py)", exitCode: 1)
}
logger.log("Resolved Bip repo root: \(bipRoot.path)")

let modelPath = discoverBestDistilModel(bipRoot: bipRoot, homeDir: homeDir, env: baseEnv)
if let modelPath {
    logger.log("Selected Hero MLX model: \(modelPath)")
} else {
    logger.log("No local Distil MLX model found under \(bipRoot.path)/models; launching daemon without --model")
}

// Clean stale sockets before spawning
removeIfExists(nativeSockPath)
removeIfExists(uiSockPath)

// Build clean shared environment
var childEnv = baseEnv
let existingPath = baseEnv["PATH"] ?? "/usr/bin:/bin:/usr/sbin:/sbin"
childEnv["PATH"] = "/opt/homebrew/bin:\(homeDir.path)/.local/bin:\(existingPath)"
childEnv["HF_HUB_OFFLINE"] = "1"
childEnv["TRANSFORMERS_OFFLINE"] = "1"
childEnv["PYTHONUNBUFFERED"] = "1"
childEnv["BIP_NATIVE_SOCK"] = nativeSockPath
childEnv["BIP_NATIVE_SOCKET"] = nativeSockPath
let rawVoiceId = baseEnv["BIP_VOICE_ID"]?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
let voiceId = isSafeIdentifier(rawVoiceId) ? rawVoiceId : "CUBXfiuKCI89YAL4"
childEnv["BIP_VOICE_ID"] = voiceId
let voiceEmbPath = bipRoot.appendingPathComponent("models/voices/\(voiceId).safetensors").path
if (baseEnv["BIP_PTTS_VOICE_PATH"]?.isEmpty ?? true) && fm.fileExists(atPath: voiceEmbPath) {
    childEnv["BIP_PTTS_VOICE_PATH"] = voiceEmbPath
}

// ---------------------------------------------------------------------------
// Component 1: BipNative -> native.sock
// ---------------------------------------------------------------------------
let nativeLogHandle = openLogHandle(url: logsDir.appendingPathComponent("native.log"), header: "BipNative")
let nativeProc = Process()
nativeProc.executableURL = nativeBinURL
nativeProc.arguments = ["--socket", nativeSockPath]
nativeProc.environment = childEnv
nativeProc.standardInput = FileHandle.nullDevice
nativeProc.standardOutput = nativeLogHandle
nativeProc.standardError = nativeLogHandle
nativeProc.terminationHandler = { proc in
    supervisor.shutdown(reason: "BipNative exited (status=\(proc.terminationStatus))", exitCode: proc.terminationStatus)
}

do {
    try nativeProc.run()
    supervisor.register(native: nativeProc, daemon: nil, overlay: nil)
    logger.log("Started BipNative (pid=\(nativeProc.processIdentifier)) -> \(nativeSockPath)")
} catch {
    supervisor.shutdown(reason: "Failed to start BipNative: \(error)", exitCode: 1)
}

guard waitForSocket(nativeSockPath, process: nativeProc, timeoutSec: 5.0) else {
    supervisor.shutdown(reason: "Timed out waiting 5s for \(nativeSockPath)", exitCode: 1)
}
logger.log("BipNative socket ready at \(nativeSockPath)")

// ---------------------------------------------------------------------------
// Component 2: Python core.daemon (Auto Online/Offline mode) -> ui.sock
// ---------------------------------------------------------------------------
let daemonLogHandle = openLogHandle(url: logsDir.appendingPathComponent("daemon.log"), header: "core.daemon")
let daemonProc = Process()
daemonProc.executableURL = bipRoot.appendingPathComponent(".venv/bin/python")
daemonProc.currentDirectoryURL = bipRoot
var daemonArgs = [
    "-m", "core.daemon",
    "--socket", uiSockPath,
    "--native-socket", nativeSockPath,
]
if let modelPath {
    daemonArgs.append(contentsOf: ["--model", modelPath])
    childEnv["BIP_MODEL_PATH"] = modelPath
}
daemonProc.arguments = daemonArgs
daemonProc.environment = childEnv
daemonProc.standardInput = FileHandle.nullDevice
daemonProc.standardOutput = daemonLogHandle
daemonProc.standardError = daemonLogHandle
daemonProc.terminationHandler = { proc in
    supervisor.shutdown(reason: "core.daemon exited (status=\(proc.terminationStatus))", exitCode: proc.terminationStatus)
}

do {
    try daemonProc.run()
    supervisor.register(native: nil, daemon: daemonProc, overlay: nil)
    logger.log("Started core.daemon (pid=\(daemonProc.processIdentifier), mode=auto) -> \(uiSockPath)")
} catch {
    supervisor.shutdown(reason: "Failed to start core.daemon: \(error)", exitCode: 1)
}

guard waitForSocket(uiSockPath, process: daemonProc, timeoutSec: 15.0) else {
    supervisor.shutdown(reason: "Timed out waiting 15s for \(uiSockPath)", exitCode: 1)
}
logger.log("core.daemon socket ready at \(uiSockPath)")

// ---------------------------------------------------------------------------
// Component 3: BipOverlay (Menu Bar + Mascot + Opt+B + Quit Bip)
// ---------------------------------------------------------------------------
let overlayLogHandle = openLogHandle(url: logsDir.appendingPathComponent("overlay.log"), header: "BipOverlay")
let overlayProc = Process()
overlayProc.executableURL = overlayBinURL
overlayProc.arguments = ["--socket", uiSockPath]
overlayProc.environment = childEnv
overlayProc.standardInput = FileHandle.nullDevice
overlayProc.standardOutput = overlayLogHandle
overlayProc.standardError = overlayLogHandle
overlayProc.terminationHandler = { proc in
    supervisor.shutdown(reason: "BipOverlay exited (status=\(proc.terminationStatus))", exitCode: 0)
}

do {
    try overlayProc.run()
    supervisor.register(native: nil, daemon: nil, overlay: overlayProc)
    logger.log("Started BipOverlay (pid=\(overlayProc.processIdentifier)) attached to \(uiSockPath)")
} catch {
    supervisor.shutdown(reason: "Failed to start BipOverlay: \(error)", exitCode: 1)
}

logger.log("All 3 Bip components running cleanly (BipNative + core.daemon + BipOverlay).")
dispatchMain()
