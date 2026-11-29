import BipOverlayCore
import SwiftUI

// MARK: - Persistent Compact Floating HUD Pill

struct HUDPillView: View {
    let engine: ChoreographyEngine
    let now: Date

    var body: some View {
        HStack(spacing: 10) {
            // Live status indicator + state label
            HStack(spacing: 6) {
                Circle()
                    .fill(statusColor)
                    .frame(width: 8, height: 8)
                    .shadow(color: statusColor.opacity(0.95), radius: 5)

                Text("Bip")
                    .font(.system(size: 12, weight: .bold, design: .rounded))
                    .foregroundStyle(Color.white)

                Text(engine.agentState.displayLabel)
                    .font(.system(size: 11.5, weight: .medium, design: .monospaced))
                    .foregroundStyle(BipTheme.textSecondary)

                if engine.agentState == .listening {
                    AudioRMSMeterView(rms: engine.audioRMS)
                }
            }

            pillDivider

            // Offline / Online badge
            HStack(spacing: 5) {
                Image(systemName: engine.isOffline ? "shield.lefthalf.filled" : "globe")
                    .font(.system(size: 10.5, weight: .bold))
                Text(engine.isOffline ? "local · 0 B cloud" : "online")
                    .font(.system(size: 11, weight: .semibold, design: .monospaced))
            }
            .foregroundStyle(engine.isOffline ? BipTheme.emerald : BipTheme.geminiPurple)
            .padding(.horizontal, 8)
            .padding(.vertical, 3)
            .background(
                Capsule(style: .continuous)
                    .fill((engine.isOffline ? BipTheme.emerald : BipTheme.geminiPurple).opacity(0.16))
                    .overlay(
                        Capsule(style: .continuous)
                            .stroke((engine.isOffline ? BipTheme.emerald : BipTheme.geminiPurple).opacity(0.45), lineWidth: 0.9)
                    )
            )

            // Live latency readout
            if let latencyMs = engine.latestLatencyMs {
                pillDivider
                HStack(spacing: 4) {
                    Image(systemName: "bolt.fill")
                        .font(.system(size: 10, weight: .bold))
                        .foregroundStyle(BipTheme.cyan)
                    Text("\(latencyMs) ms")
                        .font(.system(size: 11.5, weight: .semibold, design: .monospaced))
                        .monospacedDigit()
                        .foregroundStyle(BipTheme.textPrimary)
                }
            }

            // PII Redaction Counter (shown when > 0)
            if engine.totalPIIRedacted > 0 {
                pillDivider
                HStack(spacing: 4) {
                    Image(systemName: "eye.slash.fill")
                        .font(.system(size: 10, weight: .bold))
                        .foregroundStyle(BipTheme.geminiGold)
                    Text("\(engine.totalPIIRedacted) PII redacted")
                        .font(.system(size: 11, weight: .semibold, design: .monospaced))
                        .monospacedDigit()
                        .foregroundStyle(BipTheme.geminiGold)
                }
            }

            // Active countdown timer badge
            if let timer = engine.activeTimer, timer.state == "running", !timer.isExpired(at: now) {
                pillDivider
                HStack(spacing: 4) {
                    Image(systemName: "timer")
                        .font(.system(size: 10.5, weight: .bold))
                        .foregroundStyle(BipTheme.cyan)
                    Text("\(timer.label) \(timer.formattedRemaining(at: now))")
                        .font(.system(size: 11.5, weight: .semibold, design: .monospaced))
                        .monospacedDigit()
                        .foregroundStyle(BipTheme.textPrimary)
                }
            }

            // Lights Out indicator badge when active
            if engine.lightsOutEnabled {
                pillDivider
                HStack(spacing: 4) {
                    Image(systemName: "moon.fill")
                        .font(.system(size: 10, weight: .bold))
                        .foregroundStyle(BipTheme.cyan)
                    Text("⌥⌘L")
                        .font(.system(size: 10.5, weight: .semibold, design: .monospaced))
                        .foregroundStyle(BipTheme.cyan)
                }
            }
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 8)
        .background(
            Capsule(style: .continuous)
                .fill(BipTheme.glassFill)
                .overlay(
                    Capsule(style: .continuous)
                        .stroke(pillBorderColor, lineWidth: 1.2)
                )
        )
        .shadow(color: pillShadowColor, radius: 16, y: 4)
    }

    private var pillDivider: some View {
        Rectangle()
            .fill(Color.white.opacity(0.16))
            .frame(width: 1, height: 14)
    }

    private var statusColor: Color {
        switch engine.agentState {
        case .idle: return Color.white.opacity(0.55)
        case .wakeArmed: return BipTheme.emerald
        case .listening, .prefilling, .thinking, .acting, .speaking:
            return engine.cursorStyle == .geminiHalo ? BipTheme.geminiPurple : BipTheme.cyan
        case .confirm, .error:
            return BipTheme.crimson
        }
    }

    private var pillBorderColor: Color {
        switch engine.cursorStyle {
        case .crimsonShield: return BipTheme.crimson.opacity(0.75)
        case .geminiHalo: return BipTheme.geminiPurple.opacity(0.75)
        case .cyanLocal: return BipTheme.cyan.opacity(0.45)
        }
    }

    private var pillShadowColor: Color {
        switch engine.cursorStyle {
        case .crimsonShield: return BipTheme.crimson.opacity(0.35)
        case .geminiHalo: return BipTheme.geminiPurple.opacity(0.35)
        case .cyanLocal: return Color.black.opacity(0.55)
        }
    }
}

private struct AudioRMSMeterView: View {
    let rms: Double

    var body: some View {
        HStack(spacing: 2) {
            ForEach(0..<4, id: \.self) { idx in
                let threshold = Double(idx + 1) * 0.22
                let active = rms >= threshold
                RoundedRectangle(cornerRadius: 1)
                    .fill(active ? BipTheme.cyan : Color.white.opacity(0.2))
                    .frame(width: 2.5, height: CGFloat(5 + idx * 2))
            }
        }
    }
}

// MARK: - Floating Answer Card Toast

struct AnswerCardToastView: View {
    let card: AnswerCardState

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 8) {
                HStack(spacing: 5) {
                    Image(systemName: sourceSymbol)
                        .font(.system(size: 10.5, weight: .bold))
                    Text(card.sourceBadge)
                        .font(.system(size: 11, weight: .bold, design: .monospaced))
                }
                .foregroundStyle(sourceAccent)
                .padding(.horizontal, 8)
                .padding(.vertical, 3)
                .background(
                    Capsule(style: .continuous)
                        .fill(sourceAccent.opacity(0.16))
                        .overlay(
                            Capsule(style: .continuous)
                                .stroke(sourceAccent.opacity(0.5), lineWidth: 0.9)
                        )
                )

                Spacer()

                if card.cachedAgeSec > 0 {
                    Text("cached \(card.cachedAgeSec)s ago")
                        .font(.system(size: 10.5, weight: .medium, design: .monospaced))
                        .foregroundStyle(BipTheme.textSecondary)
                }
            }

            Text(card.text)
                .font(.system(size: 13, weight: .medium, design: .rounded))
                .foregroundStyle(BipTheme.textPrimary)
                .fixedSize(horizontal: false, vertical: true)

            if !card.citations.isEmpty {
                HStack(spacing: 6) {
                    ForEach(card.citations.prefix(3)) { citation in
                        HStack(spacing: 4) {
                            Image(systemName: "link")
                                .font(.system(size: 9.5, weight: .semibold))
                            Text(citation.title)
                                .font(.system(size: 10.5, weight: .medium, design: .rounded))
                                .lineLimit(1)
                        }
                        .foregroundStyle(BipTheme.textSecondary)
                        .padding(.horizontal, 7)
                        .padding(.vertical, 3)
                        .background(
                            Capsule(style: .continuous)
                                .fill(Color.white.opacity(0.08))
                        )
                    }
                }
            }
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 12)
        .frame(maxWidth: 460, alignment: .leading)
        .background(
            RoundedRectangle(cornerRadius: 16, style: .continuous)
                .fill(BipTheme.glassFill)
                .overlay(
                    RoundedRectangle(cornerRadius: 16, style: .continuous)
                        .stroke(sourceAccent.opacity(0.55), lineWidth: 1.2)
                )
        )
        .shadow(color: Color.black.opacity(0.55), radius: 18, y: 6)
    }

    private var sourceAccent: Color {
        switch card.source.lowercased() {
        case "tavily_cache": return BipTheme.emerald
        case "tavily": return BipTheme.cyan
        case "gemini": return BipTheme.geminiPurple
        default: return BipTheme.cyan
        }
    }

    private var sourceSymbol: String {
        switch card.source.lowercased() {
        case "tavily_cache": return "bolt.horizontal.circle.fill"
        case "tavily": return "globe"
        case "gemini": return "sparkles"
        default: return "cpu"
        }
    }
}
