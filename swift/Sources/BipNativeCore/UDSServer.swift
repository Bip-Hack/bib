import Darwin
import Foundation

/// Thread-safe client connection handle for NDJSON UDS framing.
private final class ClientConnection: @unchecked Sendable {
    let fd: Int32
    private let writeLock = NSLock()
    private var closed = false
    var subscribedToEvents = false

    init(fd: Int32) {
        self.fd = fd
    }

    func sendLine(_ data: Data) {
        writeLock.lock()
        defer { writeLock.unlock() }
        guard !closed else { return }
        var payload = data
        if payload.last != 0x0A {
            payload.append(0x0A)
        }
        payload.withUnsafeBytes { rawBuf in
            guard let base = rawBuf.baseAddress else { return }
            var totalSent = 0
            while totalSent < payload.count {
                let n = Darwin.write(fd, base.advanced(by: totalSent), payload.count - totalSent)
                if n <= 0 {
                    break
                }
                totalSent += n
            }
        }
    }

    func close() {
        writeLock.lock()
        defer { writeLock.unlock() }
        guard !closed else { return }
        closed = true
        Darwin.close(fd)
    }
}

/// NDJSON Unix Domain Socket RPC server (`~/Library/Caches/Bip/native.sock`, dir `0o700`, sock `0o600`).
public final class UDSServer: @unchecked Sendable {
    public static let maxClientBufferBytes = 4 * 1024 * 1024

    public static var defaultSocketPath: String {
        let home = NSHomeDirectory()
        return (home as NSString).appendingPathComponent("Library/Caches/Bip/native.sock")
    }

    public let socketPath: String
    public let axReader: AXReader
    public let macActions: MacActions
    public let powerGuard: PowerGuard
    public let networkMonitor: NetworkMonitor

    private let lock = NSLock()
    private let acceptQueue = DispatchQueue(label: "dev.plovhack.bip.uds.accept", qos: .userInteractive)
    private let clientQueue = DispatchQueue(label: "dev.plovhack.bip.uds.clients", qos: .userInteractive, attributes: .concurrent)

    private var listenFD: Int32 = -1
    private var acceptSource: DispatchSourceRead?
    private var clients: [Int32: ClientConnection] = [:]
    private var running = false

    public init(
        socketPath: String = UDSServer.defaultSocketPath,
        axReader: AXReader,
        macActions: MacActions,
        powerGuard: PowerGuard,
        networkMonitor: NetworkMonitor
    ) {
        self.socketPath = socketPath
        self.axReader = axReader
        self.macActions = macActions
        self.powerGuard = powerGuard
        self.networkMonitor = networkMonitor
    }

    /// Starts listening on the Unix domain socket with `0o700` parent directory and `0o600` socket file permissions.
    public func start() throws {
        signal(SIGPIPE, SIG_IGN)

        let sockURL = URL(fileURLWithPath: socketPath)
        let dirURL = sockURL.deletingLastPathComponent()

        try FileManager.default.createDirectory(
            at: dirURL,
            withIntermediateDirectories: true,
            attributes: [.posixPermissions: 0o700]
        )
        _ = chmod(dirURL.path, 0o700)

        // Remove stale socket file if present (CWE-73: verify S_IFSOCK via lstat before unlink)
        var st = Darwin.stat()
        if Darwin.lstat(socketPath, &st) == 0 {
            guard (st.st_mode & S_IFMT) == S_IFSOCK else {
                throw NSError(
                    domain: "BipNative.UDSServer",
                    code: Int(EEXIST),
                    userInfo: [NSLocalizedDescriptionKey: "Refusing to unlink non-socket path: \(socketPath)"]
                )
            }
            guard Darwin.unlink(socketPath) == 0 else {
                throw posixError("unlink(\(socketPath)) failed")
            }
        } else if errno != ENOENT {
            throw posixError("lstat(\(socketPath)) failed")
        }

        let fd = Darwin.socket(AF_UNIX, SOCK_STREAM, 0)
        guard fd >= 0 else {
            throw posixError("socket() failed")
        }

        var addr = sockaddr_un()
        addr.sun_family = sa_family_t(AF_UNIX)
        let maxPathLen = MemoryLayout.size(ofValue: addr.sun_path)
        let utf8Bytes = Array(socketPath.utf8)
        guard utf8Bytes.count < maxPathLen else {
            Darwin.close(fd)
            throw NSError(
                domain: "BipNative.UDSServer",
                code: Int(ENAMETOOLONG),
                userInfo: [NSLocalizedDescriptionKey: "Socket path exceeds sun_path limit (\(maxPathLen - 1) bytes): \(socketPath)"]
            )
        }

        withUnsafeMutableBytes(of: &addr.sun_path) { rawPtr in
            rawPtr.initializeMemory(as: UInt8.self, repeating: 0)
            for (idx, byte) in utf8Bytes.enumerated() {
                rawPtr[idx] = byte
            }
        }

        let addrLen = socklen_t(MemoryLayout<sockaddr_un>.size)
        let bindRC = withUnsafePointer(to: &addr) { ptr in
            ptr.withMemoryRebound(to: sockaddr.self, capacity: 1) { sa in
                Darwin.bind(fd, sa, addrLen)
            }
        }
        guard bindRC == 0 else {
            let err = posixError("bind(\(socketPath)) failed")
            Darwin.close(fd)
            throw err
        }

        // Enforce 0o600 socket permissions immediately after bind
        guard chmod(socketPath, 0o600) == 0 else {
            let err = posixError("chmod(0600, \(socketPath)) failed")
            Darwin.close(fd)
            unlink(socketPath)
            throw err
        }

        guard Darwin.listen(fd, 32) == 0 else {
            let err = posixError("listen() failed")
            Darwin.close(fd)
            unlink(socketPath)
            throw err
        }

        // Set non-blocking mode for DispatchSource accept loop
        let currentFlags = fcntl(fd, F_GETFL, 0)
        if currentFlags >= 0 {
            _ = fcntl(fd, F_SETFL, currentFlags | O_NONBLOCK)
        }

        let source = DispatchSource.makeReadSource(fileDescriptor: fd, queue: acceptQueue)
        source.setEventHandler { [weak self] in
            self?.acceptPendingClients()
        }
        source.setCancelHandler {
            Darwin.close(fd)
        }

        lock.lock()
        self.listenFD = fd
        self.acceptSource = source
        self.running = true
        lock.unlock()

        source.resume()
    }

    public func stop() {
        lock.lock()
        guard running else {
            lock.unlock()
            return
        }
        running = false
        let source = acceptSource
        acceptSource = nil
        let activeClients = Array(clients.values)
        clients.removeAll()
        listenFD = -1
        lock.unlock()

        source?.cancel()
        for conn in activeClients {
            conn.close()
        }
        var st = Darwin.stat()
        if Darwin.lstat(socketPath, &st) == 0, (st.st_mode & S_IFMT) == S_IFSOCK {
            _ = Darwin.unlink(socketPath)
        }
    }

    /// Broadcasts an asynchronous event (`timer_update`, `network_state`) to subscribed clients.
    public func broadcastEvent<T: Encodable>(_ event: T) {
        guard let data = try? JSONEncoder().encode(event) else { return }
        lock.lock()
        let targets = clients.values.filter { $0.subscribedToEvents }
        lock.unlock()
        for conn in targets {
            conn.sendLine(data)
        }
    }

    /// Directly handles a single RPCRequest (exposed publicly for clean in-process & UDS testing).
    public func handleRequest(_ request: RPCRequest) async -> RPCResponse {
        let params = request.params ?? [:]

        switch request.method {
        case "health":
            let status = TCCHealthChecker.currentHealth(
                powerGuard: powerGuard,
                networkMonitor: networkMonitor
            )
            return encodeResult(id: request.id, value: status)

        case "network_state":
            let state = networkMonitor.state()
            return encodeResult(id: request.id, value: state)

        case "snapshot":
            let appName = params["app"]?.stringValue
            let goal = params["goal"]?.stringValue
            let maxElements = params["max_elements"]?.intValue ?? AXPruner.maxElementsDefault
            let pid = params["pid"]?.intValue.map { Int32(clamping: $0) }
            let snap = axReader.captureSnapshot(appName: appName, goal: goal, maxElements: maxElements, pid: pid)
            return encodeResult(id: request.id, value: snap)

        case "execute_tool":
            guard let tool = params["tool"]?.stringValue, !tool.isEmpty else {
                return RPCResponse(id: request.id, ok: false, error: "Missing required param: tool")
            }
            let args = params["args"]?.objectValue ?? [:]
            let snapshotId = params["snapshot_id"]?.stringValue
            let result = await macActions.execute(tool: tool, args: args, snapshotId: snapshotId)
            return encodeResult(id: request.id, value: result)

        case "capture_window":
            guard let widInt = params["window_id"]?.intValue, widInt >= 0 else {
                return RPCResponse(id: request.id, ok: false, error: "Missing required param: window_id")
            }
            let maxDim = params["max_dimension"]?.intValue ?? WindowCapture.maxDimensionDefault
            let includeBase64 = params["include_base64"]?.boolValue ?? true
            let outputPath = params["output_path"]?.stringValue
            let capture = await WindowCapture.captureWindow(
                windowId: UInt32(widInt),
                maxDimension: maxDim,
                includeBase64: includeBase64,
                outputPath: outputPath
            )
            return encodeResult(id: request.id, value: capture)

        case "subscribe":
            return RPCResponse(id: request.id, ok: true, result: .object(["subscribed": .bool(true)]))

        default:
            return RPCResponse(id: request.id, ok: false, error: "Unknown RPC method: \(request.method)")
        }
    }

    // MARK: - Internal Accept & Per-Client Loop

    private func acceptPendingClients() {
        lock.lock()
        let fd = listenFD
        let isRunning = running
        lock.unlock()
        guard isRunning, fd >= 0 else { return }

        while true {
            var clientAddr = sockaddr_un()
            var clientLen = socklen_t(MemoryLayout<sockaddr_un>.size)
            let clientFD = withUnsafeMutablePointer(to: &clientAddr) { ptr in
                ptr.withMemoryRebound(to: sockaddr.self, capacity: 1) { sa in
                    Darwin.accept(fd, sa, &clientLen)
                }
            }
            if clientFD < 0 {
                if errno == EAGAIN || errno == EWOULDBLOCK {
                    break
                }
                break
            }

            // Ensure blocking reads on client socket
            let flags = fcntl(clientFD, F_GETFL, 0)
            if flags >= 0 {
                _ = fcntl(clientFD, F_SETFL, flags & ~O_NONBLOCK)
            }
            var noSigPipe: Int32 = 1
            _ = setsockopt(clientFD, SOL_SOCKET, SO_NOSIGPIPE, &noSigPipe, socklen_t(MemoryLayout<Int32>.size))

            let conn = ClientConnection(fd: clientFD)
            lock.lock()
            clients[clientFD] = conn
            lock.unlock()

            clientQueue.async { [weak self] in
                self?.serveClient(conn)
            }
        }
    }

    private func serveClient(_ conn: ClientConnection) {
        defer {
            lock.lock()
            clients.removeValue(forKey: conn.fd)
            lock.unlock()
            conn.close()
        }

        var buffer = Data()
        var chunk = [UInt8](repeating: 0, count: 4096)

        while true {
            let bytesRead = Darwin.read(conn.fd, &chunk, chunk.count)
            if bytesRead <= 0 {
                break
            }
            if buffer.count + bytesRead > Self.maxClientBufferBytes {
                let errResp = RPCResponse(
                    id: nil,
                    ok: false,
                    error: "Client frame exceeded maximum buffer size (\(Self.maxClientBufferBytes) bytes)"
                )
                if let data = try? JSONEncoder().encode(errResp) {
                    conn.sendLine(data)
                }
                break
            }
            buffer.append(chunk, count: bytesRead)

            while let newlineIdx = buffer.firstIndex(of: 0x0A) {
                let lineData = buffer.subdata(in: 0..<newlineIdx)
                buffer.removeSubrange(0...newlineIdx)
                guard !lineData.isEmpty else { continue }
                processLine(lineData, on: conn)
            }
        }
    }

    private func processLine(_ lineData: Data, on conn: ClientConnection) {
        let decoder = JSONDecoder()
        let encoder = JSONEncoder()

        let request: RPCRequest
        do {
            request = try decoder.decode(RPCRequest.self, from: lineData)
        } catch {
            let errResp = RPCResponse(id: nil, ok: false, error: "Invalid JSON request: \(error.localizedDescription)")
            if let data = try? encoder.encode(errResp) {
                conn.sendLine(data)
            }
            return
        }

        if request.method == "subscribe" {
            lock.lock()
            conn.subscribedToEvents = true
            lock.unlock()
            let resp = RPCResponse(id: request.id, ok: true, result: .object(["subscribed": .bool(true)]))
            if let data = try? encoder.encode(resp) {
                conn.sendLine(data)
            }
            // Immediately push current network state to new subscribers
            if let netData = try? encoder.encode(networkMonitor.state()) {
                conn.sendLine(netData)
            }
            return
        }

        let sem = DispatchSemaphore(value: 0)
        Task {
            let response = await self.handleRequest(request)
            if let data = try? encoder.encode(response) {
                conn.sendLine(data)
            }
            sem.signal()
        }
        sem.wait()
    }

    private func encodeResult<T: Encodable>(id: String?, value: T) -> RPCResponse {
        do {
            let jsonVal = try encodeToJSONValue(value)
            return RPCResponse(id: id, ok: true, result: jsonVal)
        } catch {
            return RPCResponse(id: id, ok: false, error: "Encoding error: \(error.localizedDescription)")
        }
    }

    private func posixError(_ context: String) -> NSError {
        let code = errno
        let msg = String(cString: strerror(code))
        return NSError(
            domain: "BipNative.UDSServer",
            code: Int(code),
            userInfo: [NSLocalizedDescriptionKey: "\(context): \(msg) (errno=\(code))"]
        )
    }

    deinit {
        stop()
    }
}
