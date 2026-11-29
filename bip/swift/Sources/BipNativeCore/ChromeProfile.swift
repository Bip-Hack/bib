import Foundation

/// The user's own Chrome: the personal profile (BIP_CHROME_PROFILE, default "Profile 1") in the MAIN Chrome process.
/// "Default" is an employer account and is never opened. Chromes started with a temporary `--user-data-dir`
/// (T3's preview browsers) are never the user's Chrome. Pure logic here; MacActions does the side effects.
public enum ChromeProfile {
    public static let appName = "Google Chrome"
    public static let bundleId = "com.google.Chrome"
    public static let defaultProfile = "Profile 1"
    static let mainBinarySuffix = "/Google Chrome.app/Contents/MacOS/Google Chrome"

    /// BIP_CHROME_PROFILE, default "Profile 1"; "Default", '/', NUL or a leading '-' fall back to the default.
    public static func profileDirectory(env: [String: String] = ProcessInfo.processInfo.environment) -> String {
        let raw = (env["BIP_CHROME_PROFILE"] ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        if raw.isEmpty || raw.lowercased() == "default" || raw.contains("/") || raw.contains("\u{0}") || raw.hasPrefix("-") {
            return defaultProfile
        }
        return raw
    }

    /// `/usr/bin/open` arguments: hands the URL (or a new window) to the running main Chrome, or starts it.
    public static func openArguments(url: String?, profile: String = profileDirectory()) -> [String] {
        let safe = (profile.lowercased() == "default" || profile.contains("/") || profile.hasPrefix("-")) ? defaultProfile : profile
        var args = ["-na", appName, "--args", "--profile-directory=\(safe)"]
        if let url, !url.isEmpty {
            args.append(url)
        }
        return args
    }

    public struct ChromeProcess: Equatable {
        public let pid: Int32
        public let isTemp: Bool
    }

    /// Chrome main processes in `ps -axo pid=,command=` output (helpers and renderers excluded).
    public static func chromeProcesses(psOutput: String) -> [ChromeProcess] {
        var out: [ChromeProcess] = []
        for rawLine in psOutput.split(separator: "\n") {
            let line = rawLine.trimmingCharacters(in: .whitespaces)
            guard let space = line.firstIndex(of: " "), let pid = Int32(line[..<space]) else { continue }
            let command = String(line[space...]).trimmingCharacters(in: .whitespaces)
            guard let range = command.range(of: mainBinarySuffix) else { continue }
            let rest = command[range.upperBound...]
            // "Google Chrome Helper" and friends continue the binary name; the main binary ends here.
            if let next = rest.first, next != " " { continue }
            if rest.contains("--type=") { continue }
            out.append(ChromeProcess(pid: pid, isTemp: rest.contains("--user-data-dir")))
        }
        return out
    }

    /// The main (user's) Chrome pid: a Chrome without `--user-data-dir`.
    public static func mainPid(psOutput: String) -> Int32? {
        chromeProcesses(psOutput: psOutput).first { !$0.isTemp }?.pid
    }

    public static func isMainChrome(pid: Int32, psOutput: String) -> Bool {
        mainPid(psOutput: psOutput) == pid
    }

    /// Chords that open or close Chrome windows or tabs: they must land in the main Chrome.
    public static func isWindowChord(_ chord: String) -> Bool {
        let c = chord.lowercased().replacingOccurrences(of: " ", with: "")
        return ["cmd+n", "cmd+t", "cmd+w", "cmd+shift+n", "cmd+shift+t", "cmd+shift+w"].contains(c)
    }
}
