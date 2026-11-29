import BipOverlayCore
import SwiftUI

/// Rounded speech bubble with a small tail on the bottom edge pointing down at the mascot.
struct MascotBubbleShape: Shape {
    /// Distance from the trailing (or leading when `tailFromLeading` is true) edge to the tail tip.
    let tailInset: CGFloat
    var tailFromLeading: Bool = false
    var cornerRadius: CGFloat = 15.0
    var tailSize = CGSize(width: 16.0, height: 9.0)

    /// One continuous outline (body + tail), so fill and stroke stay seamless where the tail joins.
    func path(in rect: CGRect) -> Path {
        let box = CGRect(x: rect.minX, y: rect.minY, width: rect.width, height: max(0.0, rect.height - tailSize.height))
        let radius = min(cornerRadius, box.height / 2.0, box.width / 2.0)
        let half = tailSize.width / 2.0
        let rawTipX = tailFromLeading ? (rect.minX + tailInset) : (rect.maxX - tailInset)
        let tipX = min(max(rawTipX, box.minX + radius + half), box.maxX - radius - half)
        let belly = box.maxY + tailSize.height * 0.45

        var path = Path()
        path.move(to: CGPoint(x: box.minX + radius, y: box.minY))
        path.addLine(to: CGPoint(x: box.maxX - radius, y: box.minY))
        path.addArc(
            tangent1End: CGPoint(x: box.maxX, y: box.minY),
            tangent2End: CGPoint(x: box.maxX, y: box.minY + radius),
            radius: radius
        )
        path.addLine(to: CGPoint(x: box.maxX, y: box.maxY - radius))
        path.addArc(
            tangent1End: CGPoint(x: box.maxX, y: box.maxY),
            tangent2End: CGPoint(x: box.maxX - radius, y: box.maxY),
            radius: radius
        )
        path.addLine(to: CGPoint(x: tipX + half, y: box.maxY))
        path.addQuadCurve(to: CGPoint(x: tipX, y: rect.maxY), control: CGPoint(x: tipX + 1.5, y: belly))
        path.addQuadCurve(to: CGPoint(x: tipX - half, y: box.maxY), control: CGPoint(x: tipX - 1.5, y: belly))
        path.addLine(to: CGPoint(x: box.minX + radius, y: box.maxY))
        path.addArc(
            tangent1End: CGPoint(x: box.minX, y: box.maxY),
            tangent2End: CGPoint(x: box.minX, y: box.maxY - radius),
            radius: radius
        )
        path.addLine(to: CGPoint(x: box.minX, y: box.minY + radius))
        path.addArc(
            tangent1End: CGPoint(x: box.minX, y: box.minY),
            tangent2End: CGPoint(x: box.minX + radius, y: box.minY),
            radius: radius
        )
        path.closeSubpath()
        return path
    }
}

/// Compact dark-glass speech bubble above the pet: what Bip hears, does and says. Crimson border when blocked.
struct MascotBubbleView: View {
    let bubble: MascotBubble
    /// Distance from the bubble's trailing (or leading) edge to the mascot's center line.
    let tailInset: CGFloat
    /// Hard upper bound on the bubble's width so it wraps cleanly inside the dock panel and never clips.
    var maxWidth: CGFloat = 264.0
    /// When true, the bubble aligns leading and its tail points down near the leading edge (near left screen edge).
    var tailFromLeading: Bool = false

    var body: some View {
        let trimmedText = bubble.text.trimmingCharacters(in: .whitespacesAndNewlines)
        if !trimmedText.isEmpty {
            HStack(alignment: .top, spacing: 8) {
                Image(systemName: symbol)
                    .font(.system(size: 13, weight: .bold))
                    .foregroundStyle(accent)
                    .frame(width: 17, height: 19)

                VStack(alignment: .leading, spacing: 4) {
                    Text(trimmedText)
                        .font(.system(size: 14, weight: .semibold, design: .rounded))
                        .foregroundStyle(BipTheme.textPrimary)
                        .lineSpacing(1.5)
                        .lineLimit(4)
                        .truncationMode(.tail)
                        .multilineTextAlignment(.leading)
                        .fixedSize(horizontal: false, vertical: true)
                        .layoutPriority(1)

                    if let caption = bubble.caption?.trimmingCharacters(in: .whitespacesAndNewlines), !caption.isEmpty {
                        Text(caption)
                            .font(.system(size: 11, weight: .semibold, design: .monospaced))
                            .monospacedDigit()
                            .foregroundStyle(accent)
                            .lineLimit(1)
                            .truncationMode(.tail)
                    }
                }
            }
            .padding(.horizontal, 12)
            .padding(.top, 10)
            .padding(.bottom, 18)
            .background(
                MascotBubbleShape(tailInset: tailInset, tailFromLeading: tailFromLeading)
                    .fill(BipTheme.glassFill)
            )
            .overlay(
                MascotBubbleShape(tailInset: tailInset, tailFromLeading: tailFromLeading)
                    .stroke(accent.opacity(bubble.tone == .blocked ? 0.95 : 0.55), lineWidth: bubble.tone == .blocked ? 1.8 : 1.2)
            )
            .shadow(color: (bubble.tone == .blocked ? BipTheme.crimson : Color.black).opacity(0.45), radius: 10, y: 3)
            // Hugs short lines and wraps long ones strictly within `maxWidth`, aligned with the mascot.
            .frame(maxWidth: maxWidth, alignment: tailFromLeading ? .leading : .trailing)
            .accessibilityElement(children: .combine)
            .accessibilityLabel("Bip: \(trimmedText)")
        }
    }

    private var accent: Color {
        switch bubble.tone {
        case .hearing: return BipTheme.emerald
        case .acting: return BipTheme.cyan
        case .speaking: return BipTheme.cyan
        case .blocked: return BipTheme.crimsonBright
        }
    }

    private var symbol: String {
        switch bubble.tone {
        case .hearing: return "waveform"
        case .acting: return "bolt.fill"
        case .speaking: return "speaker.wave.2.fill"
        case .blocked: return "lock.shield.fill"
        }
    }
}

/// Live countdown chip the mascot keeps beside it while a Bip timer runs.
struct MascotTimerChipView: View {
    let timer: ActiveTimerState

    var body: some View {
        TimelineView(.periodic(from: .now, by: 0.5)) { timeline in
            if !timer.isExpired(at: timeline.date) {
                HStack(spacing: 5) {
                    Image(systemName: "timer")
                        .font(.system(size: 11, weight: .bold))
                        .foregroundStyle(BipTheme.cyan)
                    Text("\(timer.label) \(timer.formattedRemaining(at: timeline.date))")
                        .font(.system(size: 12, weight: .semibold, design: .monospaced))
                        .monospacedDigit()
                        .foregroundStyle(BipTheme.textPrimary)
                        .lineLimit(1)
                        .truncationMode(.tail)
                }
                .padding(.horizontal, 10)
                .padding(.vertical, 6)
                .background(
                    Capsule(style: .continuous)
                        .fill(BipTheme.glassFill)
                        .overlay(
                            Capsule(style: .continuous)
                                .stroke(BipTheme.cyan.opacity(0.5), lineWidth: 1.0)
                        )
                )
                .shadow(color: Color.black.opacity(0.45), radius: 8, y: 3)
            }
        }
    }
}
