import Foundation
import Observation
import os
import PlovCore

/// Lock-protected microphone level written straight from the audio tap thread and read by the
/// waveform every display frame. Kept outside `@Observable` state on purpose: a 60-120 Hz level
/// must not invalidate the whole panel view tree.
final class BibAudioLevelMeter: Sendable {
    static let shared = BibAudioLevelMeter()

    private struct Reading {
        var smoother = BibLevelSmoother()
        var lastPushUptime: TimeInterval = 0
    }

    private let storage = OSAllocatedUnfairLock(initialState: Reading())

    func push(rms: Float) {
        let now = ProcessInfo.processInfo.systemUptime
        storage.withLock { reading in
            reading.smoother.push(rms: Double(rms))
            reading.lastPushUptime = now
        }
    }

    func reset() {
        storage.withLock { $0 = Reading() }
    }

    /// Current smoothed level in `0...1`, decaying toward zero when buffers stop arriving.
    func level() -> Double {
        let now = ProcessInfo.processInfo.systemUptime
        return storage.withLock { reading in
            reading.smoother.decayed(secondsSinceLastPush: now - reading.lastPushUptime)
        }
    }
}

/// Conversation shown in Bib's glass panel. Typed commands and push-to-talk voice turns both
/// write here, so the panel (and the notch, which expands into the same view) always shows
/// one coherent thread.
@MainActor
@Observable
final class BibPanelSession {
    private(set) var turns: [BibPanelTurn] = []
    /// A question is in flight and no answer text has arrived yet.
    var isAwaitingAnswer: Bool = false
    var isExpanded: Bool = false
    /// The type-to-Bib input row is showing inside the conversation footer.
    var isKeyboardActive: Bool = true
    /// Incremented on each activation so the screen-edge glow can replay.
    private(set) var activationCount: Int = 0
    /// Panel rectangle in global top-left (CG) coordinates, used by the overlay glow.
    var panelScreenRect: CGRect?

    var hasTurns: Bool { !turns.isEmpty }

    /// Called after BIP's answer text changes, so the host can route it to the notch or panel.
    @ObservationIgnored var onBibTextChanged: (@MainActor () -> Void)?

    var latestBibTurnID: UUID? {
        turns.last(where: { $0.role == .bib })?.id
    }

    var lastTurnIsError: Bool {
        turns.last?.isError ?? false
    }

    func noteActivation() {
        activationCount &+= 1
    }

    func reset() {
        turns = []
        isAwaitingAnswer = false
        isKeyboardActive = true
    }

    /// Starts or updates the user's bubble. A live transcript keeps replacing the same bubble.
    func setUserText(_ text: String, live: Bool) {
        let cleaned = text.trimmingCharacters(in: .whitespacesAndNewlines)
        if live, let last = turns.last, last.role == .user, isLiveUserTurn {
            turns[turns.count - 1].text = cleaned
            return
        }
        if !live, let last = turns.last, last.role == .user, isLiveUserTurn {
            turns[turns.count - 1].text = cleaned
            isLiveUserTurn = false
            return
        }
        var turn = BibPanelTurn(role: .user, text: cleaned)
        turn.reveal.revealImmediately(tokenCount: BibTextReveal.tokens(of: cleaned).count)
        turns.append(turn)
        isLiveUserTurn = live
    }

    /// Drops an empty live bubble (listening cancelled before any words arrived).
    func discardEmptyLiveUserTurn() {
        guard isLiveUserTurn, let last = turns.last, last.role == .user else { return }
        if last.text.isEmpty {
            turns.removeLast()
        }
        isLiveUserTurn = false
    }

    func beginAwaitingAnswer() {
        isLiveUserTurn = false
        isAwaitingAnswer = true
    }

    /// Sets the answer text for the current Bib turn, creating it if needed. Streaming callers
    /// pass the cumulative text; new words get scheduled into the reveal cascade.
    func setBibText(_ raw: String, isError: Bool = false, revealInstantly: Bool = false) {
        let text = BibAnswerText.clean(raw)
        guard !text.isEmpty else { return }
        isAwaitingAnswer = false
        let now = ProcessInfo.processInfo.systemUptime
        let tokenCount = BibTextReveal.tokens(of: text).count

        if let last = turns.last, last.role == .bib, isStreamingBibTurn {
            var updated = last
            updated.text = text
            updated.isError = isError
            if revealInstantly {
                updated.reveal.revealImmediately(tokenCount: tokenCount)
            } else {
                updated.reveal.update(tokenCount: tokenCount, now: now)
            }
            turns[turns.count - 1] = updated
            onBibTextChanged?()
            return
        }

        var turn = BibPanelTurn(role: .bib, text: text, isError: isError)
        if revealInstantly {
            turn.reveal.revealImmediately(tokenCount: tokenCount)
        } else {
            turn.reveal.update(tokenCount: tokenCount, now: now)
        }
        turns.append(turn)
        isStreamingBibTurn = true
        onBibTextChanged?()
    }

    /// Closes the current Bib turn so the next answer starts a fresh one.
    func finishBibTurn() {
        isStreamingBibTurn = false
        isAwaitingAnswer = false
    }

    func fail(_ message: String) {
        isAwaitingAnswer = false
        setBibText(message, isError: true)
        finishBibTurn()
    }

    /// Starts a new exchange: closes any streaming answer so follow-ups append below.
    func beginExchange() {
        isStreamingBibTurn = false
    }

    private var isLiveUserTurn: Bool = false
    /// An answer is still arriving (voice stream deltas or a fresh typed reply).
    private(set) var isStreamingBibTurn: Bool = false
}
