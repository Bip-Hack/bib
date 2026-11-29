import CoreGraphics
import Foundation

/// What Bib's glass answer panel is doing right now. Drives the avatar, the bottom-edge
/// waveform and which controls are visible. Derived, never stored, so it cannot drift
/// from the underlying voice / command state.
public enum BibPanelPhase: String, Sendable, Equatable, CaseIterable {
    /// Panel open, nothing asked yet (type-to-Bib bar).
    case ready
    /// Microphone open, live transcript streaming into the user bubble.
    case listening
    /// Question sent, waiting for the first answer token.
    case thinking
    /// Answer text arriving or revealing, voice silent.
    case answering
    /// Voice output playing.
    case speaking
    /// Bib wants to act and waits for "Do it" / "Nah".
    case approval
    /// Last turn failed.
    case error

    public static func resolve(
        isListening: Bool,
        isAwaitingAnswer: Bool,
        isSpeaking: Bool,
        hasPendingApproval: Bool,
        hasError: Bool,
        isRevealing: Bool,
        hasTurns: Bool
    ) -> BibPanelPhase {
        if isListening { return .listening }
        if hasPendingApproval { return .approval }
        if isSpeaking { return .speaking }
        if isAwaitingAnswer { return .thinking }
        if hasError { return .error }
        if isRevealing { return .answering }
        return hasTurns ? .answering : .ready
    }

    /// Whether the luminous waveform along the bottom edge is lit.
    public var showsWaveform: Bool {
        switch self {
        case .listening, .speaking, .thinking: true
        case .ready, .answering, .approval, .error: false
        }
    }
}

/// Word-by-word reveal schedule for streamed answers. Each word gets a reveal start time;
/// words fade in over `fadeDuration` and never start earlier than `wordInterval` after the
/// previous word, so bursts of tokens still read as a calm, even cascade.
public struct BibTextReveal: Sendable, Equatable {
    public static let defaultWordInterval: TimeInterval = 0.014
    public static let defaultFadeDuration: TimeInterval = 0.24

    public private(set) var revealTimes: [TimeInterval] = []
    public var wordInterval: TimeInterval
    public var fadeDuration: TimeInterval

    public init(
        wordInterval: TimeInterval = BibTextReveal.defaultWordInterval,
        fadeDuration: TimeInterval = BibTextReveal.defaultFadeDuration
    ) {
        self.wordInterval = wordInterval
        self.fadeDuration = fadeDuration
    }

    /// Splits text into display tokens. Each token keeps its trailing whitespace so the
    /// concatenation of all tokens is exactly the original text (layout never shifts when a
    /// token becomes visible).
    public static func tokens(of text: String) -> [String] {
        var result: [String] = []
        var current = ""
        var inTrailingSpace = false
        for character in text {
            if character.isWhitespace {
                current.append(character)
                inTrailingSpace = true
            } else {
                if inTrailingSpace {
                    result.append(current)
                    current = ""
                    inTrailingSpace = false
                }
                current.append(character)
            }
        }
        if !current.isEmpty {
            result.append(current)
        }
        return result
    }

    /// Schedules reveal times for tokens that appeared since the last update.
    /// Tokens already scheduled keep their time so streaming never restarts the cascade.
    public mutating func update(tokenCount: Int, now: TimeInterval) {
        if tokenCount < revealTimes.count {
            revealTimes = Array(revealTimes.prefix(tokenCount))
            return
        }
        var previous = revealTimes.last ?? -Double.infinity
        for _ in revealTimes.count..<tokenCount {
            let start = max(now, previous + wordInterval)
            revealTimes.append(start)
            previous = start
        }
    }

    /// Marks every token as already visible (older turns, reduced motion).
    public mutating func revealImmediately(tokenCount: Int) {
        revealTimes = Array(repeating: -Double.infinity, count: tokenCount)
    }

    /// Opacity in `0...1` for the token at `index`, eased with a smoothstep.
    public func opacity(forToken index: Int, at now: TimeInterval) -> Double {
        guard index >= 0, index < revealTimes.count else { return 0 }
        let start = revealTimes[index]
        guard start.isFinite else { return 1 }
        guard fadeDuration > 0 else { return now >= start ? 1 : 0 }
        let linear = min(1, max(0, (now - start) / fadeDuration))
        return linear * linear * (3 - 2 * linear)
    }

    /// Time at which the last scheduled token is fully opaque.
    public var completionTime: TimeInterval {
        guard let last = revealTimes.last, last.isFinite else { return -Double.infinity }
        return last + fadeDuration
    }

    public func isRevealing(at now: TimeInterval) -> Bool {
        now < completionTime
    }
}

/// Deterministic luminous waveform for the panel's bottom edge. Combines a few incommensurate
/// travelling harmonics so it never visibly loops, shaped by a window that keeps the ends calm
/// near the panel's rounded corners.
public enum BibWaveform {
    public enum Mode: Sendable, Equatable {
        /// Driven by live microphone level.
        case listening
        /// Driven by a syllable-rate speech envelope.
        case speaking
        /// Low shimmering idle while the model thinks.
        case thinking
    }

    /// Syllable-like envelope in `0...1` used while Bib's voice is playing (the app does not
    /// own the TTS audio buffer, so it animates a believable speech cadence instead).
    public static func speechEnvelope(at time: TimeInterval) -> Double {
        let syllable = abs(sin(time * 2 * .pi * 2.15))
        let phrase = 0.62 + 0.38 * sin(time * 2 * .pi * 0.37 + 1.1)
        let jitter = 0.5 + 0.5 * sin(time * 2 * .pi * 5.3 + 0.4)
        return min(1, max(0, 0.30 + 0.70 * syllable * phrase * (0.75 + 0.25 * jitter)))
    }

    /// Normalized heights (`0...1`) for `count` evenly spaced samples across the edge.
    public static func samples(
        count: Int,
        time: TimeInterval,
        energy: Double,
        mode: Mode
    ) -> [Double] {
        guard count > 1 else { return count == 1 ? [0] : [] }
        let clampedEnergy = min(1, max(0, energy.isFinite ? energy : 0))
        let floor: Double
        let gain: Double
        let speed: Double
        switch mode {
        case .listening:
            floor = 0.10
            gain = 0.90
            speed = 1.0
        case .speaking:
            floor = 0.14
            gain = 0.86
            speed = 1.25
        case .thinking:
            floor = 0.12
            gain = 0.18
            speed = 0.55
        }
        let amplitude = floor + gain * clampedEnergy

        var output = [Double](repeating: 0, count: count)
        for index in 0..<count {
            let x = Double(index) / Double(count - 1)
            let t = time * speed
            let primary = 0.5 + 0.5 * sin(x * 2 * .pi * 2.3 - t * 2.9)
            let counter = 0.5 + 0.5 * sin(x * 2 * .pi * 4.7 + t * 3.7 + 0.8)
            let fine = 0.5 + 0.5 * sin(x * 2 * .pi * 9.1 - t * 6.1 + 2.1)
            let combined = 0.52 * primary + 0.33 * counter + 0.15 * fine
            // Sharpen peaks so the edge reads like a voice trace, not a soft hill.
            let shaped = pow(combined, 1.8)
            // Raised-cosine window: calm near the rounded corners, full in the middle.
            let window = 0.35 + 0.65 * sin(x * .pi)
            output[index] = min(1, max(0, shaped * amplitude * window))
        }
        return output
    }
}

/// Smoothed audio level with fast attack and slower release, written from any thread.
/// Values above `noiseFloor` map into `0...1` on a perceptual (square-root) curve.
public struct BibLevelSmoother: Sendable, Equatable {
    public var value: Double = 0
    public var attack: Double = 0.55
    public var release: Double = 0.12
    public var noiseFloor: Double = 0.006
    public var ceiling: Double = 0.16

    public init() {}

    public static func normalized(rms: Double, noiseFloor: Double = 0.006, ceiling: Double = 0.16) -> Double {
        guard rms.isFinite, ceiling > noiseFloor else { return 0 }
        let linear = (rms - noiseFloor) / (ceiling - noiseFloor)
        return min(1, max(0, linear)).squareRoot()
    }

    public mutating func push(rms: Double) {
        let target = Self.normalized(rms: rms, noiseFloor: noiseFloor, ceiling: ceiling)
        let coefficient = target > value ? attack : release
        value += (target - value) * coefficient
    }

    /// Decays a stale reading toward zero (mic paused, buffers stopped arriving).
    public func decayed(secondsSinceLastPush: TimeInterval) -> Double {
        guard secondsSinceLastPush > 0.12 else { return value }
        let factor = exp(-(secondsSinceLastPush - 0.12) * 6.0)
        return value * factor
    }
}

/// Geometry for Bib's glass answer panel, measured from the Apple Intelligence reference
/// (see the PR for the reference vs Bib comparison). All values are points.
public struct BibGlassPanelMetrics: Sendable, Equatable {
    public var compactWidth: CGFloat = 440
    public var expandedWidth: CGFloat = 620
    /// Type-to-Bib bar before the first question (a capsule).
    public var barHeight: CGFloat = 58
    public var cornerRadius: CGFloat = 34
    public var controlDiameter: CGFloat = 36
    public var controlInset: CGFloat = 14
    public var contentInsetX: CGFloat = 30
    /// Header strip holding close / avatar / expand.
    public var headerHeight: CGFloat = 64
    /// Footer strip holding mute / input / keyboard and the waveform.
    public var footerHeight: CGFloat = 66
    /// Extra footer headroom reserved when the live waveform sits in its own lane above the follow-up bar.
    public var stackedWaveformLaneHeight: CGFloat = 28
    public var minConversationHeight: CGFloat = 236
    public var compactMaxHeight: CGFloat = 600
    public var expandedMaxHeight: CGFloat = 760
    /// Transparent margin around the panel inside its window, so shadows and the waveform
    /// glow are never clipped by the window edge.
    public var windowMargin: CGFloat = 48
    /// Gap between the top of the visible screen area (below menu bar / notch) and the panel.
    public var topGap: CGFloat = 10

    public init() {}

    public func width(isExpanded: Bool) -> CGFloat {
        isExpanded ? expandedWidth : compactWidth
    }

    public func maxHeight(isExpanded: Bool, visibleScreenHeight: CGFloat) -> CGFloat {
        let preferred = isExpanded ? expandedMaxHeight : compactMaxHeight
        let available = max(minConversationHeight, visibleScreenHeight - topGap - windowMargin * 2 - 24)
        return min(preferred, available)
    }

    public func effectiveFooterHeight(showsFollowUpBar: Bool, showsWaveform: Bool) -> CGFloat {
        footerHeight + (showsFollowUpBar && showsWaveform ? stackedWaveformLaneHeight : 0)
    }

    /// Panel height for a conversation whose scrollable content measures `contentHeight`.
    public func conversationHeight(
        contentHeight: CGFloat,
        isExpanded: Bool,
        visibleScreenHeight: CGFloat,
        extraChrome: CGFloat = 0
    ) -> CGFloat {
        let chrome = headerHeight + footerHeight + max(0, extraChrome)
        let desired = chrome + max(0, contentHeight.isFinite ? contentHeight : 0)
        let upper = maxHeight(isExpanded: isExpanded, visibleScreenHeight: visibleScreenHeight)
        return min(upper, max(minConversationHeight, desired))
    }

    /// Hosting window size: always large enough for the expanded panel plus margins, so
    /// every morph happens inside SwiftUI at display refresh rate without window resizes.
    public func windowSize(visibleScreenHeight: CGFloat) -> CGSize {
        CGSize(
            width: expandedWidth + windowMargin * 2,
            height: maxHeight(isExpanded: true, visibleScreenHeight: visibleScreenHeight) + windowMargin * 2
        )
    }

    /// Window frame in AppKit coordinates (bottom-left origin), centered horizontally on the
    /// visible frame and hanging from its top edge (directly under the menu bar / notch).
    public func windowFrame(visibleFrame: CGRect) -> CGRect {
        let size = windowSize(visibleScreenHeight: visibleFrame.height)
        let x = (visibleFrame.midX - size.width / 2).rounded()
        let y = visibleFrame.maxY - topGap + windowMargin - size.height
        return CGRect(x: x, y: y.rounded(), width: size.width, height: size.height)
    }
}

/// One exchange line in the panel conversation.
public struct BibPanelTurn: Sendable, Equatable, Identifiable {
    public enum Role: String, Sendable, Equatable {
        case user
        case bib
    }

    public var id: UUID
    public var role: Role
    public var text: String
    public var isError: Bool
    public var reveal: BibTextReveal

    public init(id: UUID = UUID(), role: Role, text: String, isError: Bool = false) {
        self.id = id
        self.role = role
        self.text = text
        self.isError = isError
        self.reveal = BibTextReveal()
    }
}

/// Strips lightweight Markdown emphasis the local model sometimes emits, so the revealed
/// plain text reads cleanly on glass.
public enum BibAnswerText {
    public static func clean(_ raw: String) -> String {
        var text = raw
        for marker in ["**", "__", "`"] {
            text = text.replacingOccurrences(of: marker, with: "")
        }
        return text.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    /// Compact, locale-independent latency label: "412 ms", "1.7 s".
    public static func latencyLabel(milliseconds: Int) -> String {
        let clamped = max(0, milliseconds)
        if clamped < 1000 {
            return "\(clamped) ms"
        }
        let tenths = (clamped + 50) / 100
        return "\(tenths / 10).\(tenths % 10) s"
    }
}

/// Aligns Notch / Glass Panel typed routing with `POST /api/command` so simple single-step
/// commands (`open spotify`, `switch to finder`, `click Save`, `scroll down`, greetings)
/// never force the 8B multi-step walkthrough pipeline even when the Teach toggle is enabled.
public enum BibCommandRouting {
    private static let wakeAndPolitePrefixPattern =
        #"^\s*(?:(?:hey|hi|hallo|ok|okay|yo)[\s,]+)?(?:(?:bib|big|bip|bibb|bob|pip|beep)\b[\s,.!?:]*)?(?:(?:please|pls|can\s+you|could\s+you|would\s+you|will\s+you|kannst\s+du(?:\s+bitte)?|bitte)\s+)*"#

    private static let explicitTeachPattern =
        #"\b(?:how\s+(?:do|can|would|should)\s+i|how\s+to|teach\s+me|walk\s+me\s+through|guide\s+me|show\s+me\s+how|step[\s-]?by[\s-]?step|wie\s+(?:mache|kann|ändere|aendere|exportiere|schalte|erstelle|füge|fuege|speichere|öffne|oeffne|stelle|aktiviere|deaktiviere)\s+ich|zeig\s+mir\s+wie|erkl(?:ä|ae)r\s+mir\s+wie|f(?:ü|ue)hr\s+mich\s+durch|schritt\s+f(?:ü|ue)r\s+schritt)\b"#

    private static let multiStepConnectorPattern =
        #"\b(?:first\b.+\bthen|and\s+then|after\s+that|followed\s+by|und\s+dann|danach|anschließend|then\s+(?:click|open|select|choose|type|write|search|go\s+to|navigate|save|export|send|press|rename|move|copy|close))\b|->|→"#

    private static let greetingPattern =
        #"^(?:hey|hi|hello|hallo|servus|moin|yo|sup|heya|good\s+(?:morning|afternoon|evening)|guten\s+(?:morgen|tag|abend))(?:[\s,!?.]+(?:bip|bib|plov|plovik|buddy|there))?[\s,!?.]*$"#

    private static let simpleSingleActionPattern =
        #"^(?:click|double[\s-]?click|press|tap|hit|open(?:\s+up)?|opne|oepn|opeen|opn|openup|launch|lauch|luanch|lanuch|lunch|launc|lanch|start(?:\s+up)?|strat|satrt|strt|startup|run|fire\s+up|boot\s+up|bring\s+up|brign\s+up|pull\s+up|spin\s+up|activate|actviate|focus(?:\s+on)?|focs|switch(?:\s+over)?\s+to|swich(?:\s+over)?\s+to|swtich(?:\s+over)?\s+to|swith(?:\s+over)?\s+to|swithc(?:\s+over)?\s+to|scitch(?:\s+over)?\s+to|go(?:\s+over)?\s+to|goto|got\s+o|go\s+ot|jump\s+to|jmp\s+to|hop\s+to|change\s+to|swap\s+to|move\s+to|bring\b.+\bto\s+(?:the\s+)?front|scroll|type|hotkey|undo|mute|unmute|öffne|oeffne|starte|wechsle\s+(?:zu|zum|zur)|wechsel\s+(?:zu|zum|zur)|geh(?:e)?\s+(?:zu|zum|zur)|klick(?:e)?|mach(?:e)?\b.+\bauf)\b|\b(?:öffnen|oeffnen|starten|aufmachen)\s*[.!?]*$"#

    public static func isSimpleCommand(_ prompt: String) -> Bool {
        let raw = prompt.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !raw.isEmpty else { return false }
        if raw.range(of: explicitTeachPattern, options: [.regularExpression, .caseInsensitive]) != nil {
            return false
        }
        if raw.range(of: multiStepConnectorPattern, options: [.regularExpression, .caseInsensitive]) != nil {
            return false
        }
        if raw.range(of: greetingPattern, options: [.regularExpression, .caseInsensitive]) != nil {
            return true
        }
        let stripped = raw.replacingOccurrences(
            of: wakeAndPolitePrefixPattern,
            with: "",
            options: [.regularExpression, .caseInsensitive]
        ).trimmingCharacters(in: .whitespacesAndNewlines)
        guard !stripped.isEmpty else { return false }
        let wordCount = stripped.split(whereSeparator: \.isWhitespace).count
        guard wordCount <= 12 else { return false }
        return stripped.range(of: simpleSingleActionPattern, options: [.regularExpression, .caseInsensitive]) != nil
    }

    /// Returns the `teach_mode` wire flag for `POST /api/command`.
    /// Simple commands always send `nil` so `/api/command` runs its fast path / 2B router.
    public static func effectiveTeachMode(for prompt: String, isTeachModeEnabled: Bool) -> Bool? {
        guard isTeachModeEnabled else { return nil }
        if isSimpleCommand(prompt) {
            return nil
        }
        return true
    }
}
