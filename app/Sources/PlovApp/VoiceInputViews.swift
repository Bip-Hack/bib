import AppKit
@preconcurrency import AVFoundation
import PlovCore
@preconcurrency import Speech
import SwiftUI

/// Live microphone meter: a few rounded bars that follow the user's voice while Bib listens.
///
/// Reads `VoiceInputLevel` from a `TimelineView` that only ticks while mounted, so the
/// realtime audio tap never has to push 40 state updates per second through `@MainActor`.
struct ListeningLevelBars: View {
    let level: VoiceInputLevel
    var barCount: Int = 4
    var barWidth: CGFloat = 2.2
    var spacing: CGFloat = 1.6
    var height: CGFloat = 11
    var color: Color = .white

    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    /// Per-bar sensitivity so the meter reads as a voice shape, not a single block.
    private static let weights: [Double] = [0.62, 1.0, 0.82, 0.54, 0.9]

    var body: some View {
        TimelineView(.animation(minimumInterval: 1.0 / 30.0)) { timeline in
            let elapsed = timeline.date.timeIntervalSinceReferenceDate
            let loudness = Double(level.current)
            HStack(alignment: .center, spacing: spacing) {
                ForEach(0..<barCount, id: \.self) { index in
                    Capsule(style: .continuous)
                        .fill(color)
                        .frame(width: barWidth, height: barHeight(index: index, loudness: loudness, elapsed: elapsed))
                }
            }
            .frame(height: height)
            .animation(reduceMotion ? nil : .easeOut(duration: 0.09), value: loudness)
        }
        .accessibilityElement()
        .accessibilityLabel("Bib is listening")
    }

    private func barHeight(index: Int, loudness: Double, elapsed: TimeInterval) -> CGFloat {
        let floor = barWidth
        let weight = Self.weights[index % Self.weights.count]
        // A gentle idle breath keeps the meter visibly alive before the first word.
        let idle = reduceMotion ? 0.16 : 0.16 + 0.10 * (0.5 + 0.5 * sin(elapsed * 4.2 + Double(index) * 1.3))
        let wobble = reduceMotion ? 1.0 : 0.82 + 0.18 * sin(elapsed * 17.0 + Double(index) * 2.1)
        let fraction = max(idle, min(1.0, loudness * weight * wobble * 1.15))
        return floor + (height - floor) * CGFloat(fraction)
    }
}

/// Mic button glyph that turns into the live level meter while Bib listens.
/// Both states share one fixed footprint so the surrounding button never resizes mid-press.
struct MicGlyph: View {
    let state: PlovAppState
    var fontSize: CGFloat = 10.5
    var color: Color = .white

    var body: some View {
        ZStack {
            if state.isVoiceListening {
                ListeningLevelBars(
                    level: state.voiceInputLevel,
                    barWidth: max(1.8, fontSize * 0.2),
                    spacing: max(1.2, fontSize * 0.14),
                    height: fontSize * 1.08,
                    color: color
                )
                .transition(.opacity.combined(with: .scale(scale: 0.7)))
            } else {
                Image(systemName: "mic.fill")
                    .font(.system(size: fontSize, weight: .bold))
                    .foregroundStyle(color)
                    .transition(.opacity.combined(with: .scale(scale: 0.7)))
            }
        }
        .frame(width: fontSize * 1.25, height: fontSize * 1.15)
        .animation(PlovMotion.press, value: state.isVoiceListening)
    }
}

/// In-surface card shown when a macOS privacy switch blocks voice capture.
/// Deep-links into the exact System Settings pane and clears itself once access is granted.
struct VoicePermissionBanner: View {
    let state: PlovAppState
    let issue: VoicePermissionIssue
    var isRunningFromAppBundle: Bool = SpeechInputController.isRunningFromAppBundle
    /// False when a host (Bib's notch card) already draws the surface.
    var showsBackground: Bool = true

    private static let accent = Color(red: 1.0, green: 0.66, blue: 0.18)

    var body: some View {
        HStack(alignment: .top, spacing: 11) {
            Image(systemName: issue.symbolName)
                .font(.system(size: 13.5, weight: .semibold))
                .foregroundStyle(Self.accent)
                .frame(width: 30, height: 30)
                .background(Circle().fill(Self.accent.opacity(0.20)))
                .overlay(Circle().strokeBorder(Self.accent.opacity(0.38), lineWidth: 0.8))

            VStack(alignment: .leading, spacing: 4) {
                Text(issue.title)
                    .font(.system(size: 12.5, weight: .semibold, design: .rounded))
                    .foregroundStyle(.white)

                Text(issue.detail(isRunningFromAppBundle: isRunningFromAppBundle))
                    .font(.system(size: 11, weight: .regular, design: .rounded))
                    .foregroundStyle(.white.opacity(0.72))
                    .fixedSize(horizontal: false, vertical: true)

                Button(action: openSettings) {
                    HStack(spacing: 4) {
                        Text("Open Settings")
                        Image(systemName: "arrow.up.forward")
                            .font(.system(size: 9.5, weight: .bold))
                    }
                }
                .buttonStyle(CompactGlassButtonStyle(tint: Self.accent))
                .padding(.top, 4)
                .help("Open System Settings > Privacy & Security")
            }
            .frame(maxWidth: .infinity, alignment: .leading)

            Button(action: dismiss) {
                Image(systemName: "xmark")
                    .font(.system(size: 9, weight: .bold))
                    .foregroundStyle(.white.opacity(0.7))
                    .frame(width: 20, height: 20)
                    .background(Circle().fill(.white.opacity(0.10)))
            }
            .buttonStyle(.plain)
            .help("Dismiss")
        }
        .padding(showsBackground ? 12 : 14)
        .background {
            if showsBackground {
                ZStack {
                    VisualEffectBlurView(material: .hudWindow)
                    PlovGlass.obsidianTint.opacity(0.62)
                }
                .clipShape(RoundedRectangle(cornerRadius: 16, style: .continuous))
                .overlay(
                    RoundedRectangle(cornerRadius: 16, style: .continuous)
                        .strokeBorder(PlovGlass.specularStroke(accent: Self.accent), lineWidth: 1)
                )
                .shadow(color: .black.opacity(0.38), radius: 16, y: 6)
            }
        }
        .task(id: issue) {
            await clearWhenGranted()
        }
    }

    private func openSettings() {
        guard let url = URL(string: issue.settingsURLString) else { return }
        NSWorkspace.shared.open(url)
    }

    private func dismiss() {
        state.voicePermissionIssue = nil
        if state.speech == issue.title {
            state.speech = nil
        }
        state.voiceErrorMessage = nil
        state.syncNotchActivity()
    }

    /// Polls the cheap TCC status while visible so the card disappears as soon as the user
    /// flips the switch in System Settings, without requiring another mic tap first.
    private func clearWhenGranted() async {
        while !Task.isCancelled {
            try? await Task.sleep(for: .seconds(1))
            if Self.isGranted(issue) {
                dismiss()
                return
            }
        }
    }

    private static func isGranted(_ issue: VoicePermissionIssue) -> Bool {
        switch issue {
        case .microphone:
            AVCaptureDevice.authorizationStatus(for: .audio) == .authorized
        case .speechRecognition:
            SFSpeechRecognizer.authorizationStatus() == .authorized
        }
    }
}
