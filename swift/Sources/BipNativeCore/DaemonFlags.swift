import Foundation

/// Whitelisted core.daemon flags that Bip.app (app mode) forwards from the `BIP_DAEMON_FLAGS` environment
/// variable, e.g. `open -a Bip.app --env BIP_DAEMON_FLAGS="--no-mic --no-tts"`.
///
/// Why: the daemon must run as a child of Bip.app so macOS TCC attributes its Accessibility, Automation and
/// event-posting checks to Bip.app (an SSH-launched daemon is attributed to sshd-keygen-wrapper: every
/// AppleScript raises a modal and every CGEvent is dropped). Unattended QA nights still need a silent stack,
/// so a deploy can pass these switches through the app launch. Anything not on the list is ignored.
public enum DaemonFlags {
    public static let environmentKey = "BIP_DAEMON_FLAGS"
    public static let allowed: [String] = ["--no-mic", "--no-tts", "--offline", "--online"]

    /// Flags to append to the daemon argv, in `allowed` order, deduplicated; unknown tokens are dropped.
    public static func parse(_ raw: String?) -> [String] {
        guard let raw, !raw.isEmpty else { return [] }
        let tokens = Set(raw.split(whereSeparator: { $0 == " " || $0 == "," || $0 == "\t" }).map(String.init))
        var flags = allowed.filter { tokens.contains($0) }
        // --offline wins over --online when both are given.
        if flags.contains("--offline") { flags.removeAll { $0 == "--online" } }
        return flags
    }
}
