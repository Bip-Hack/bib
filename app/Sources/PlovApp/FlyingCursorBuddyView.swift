import AppKit
import PlovCore
import SwiftUI

/// Quadratic Bezier curve `Shape` connecting `flight.origin -> flight.control -> flight.destination`.
private struct FlightTrailShape: Shape {
    let flight: BezierFlightPath

    func path(in rect: CGRect) -> Path {
        var path = Path()
        path.move(to: flight.origin)
        path.addQuadCurve(to: flight.destination, control: flight.control)
        return path
    }
}

/// Directional pointer tip that rotates smoothly to point straight at the acquired AX target.
private struct FlightPointerTipShape: Shape {
    func path(in rect: CGRect) -> Path {
        // Points right (+X) at angle 0 so `.rotationEffect(.radians(angle))` aims cleanly.
        var path = Path()
        path.move(to: CGPoint(x: rect.maxX, y: rect.midY))
        path.addLine(to: CGPoint(x: rect.minX + rect.width * 0.14, y: rect.minY + rect.height * 0.14))
        path.addQuadCurve(
            to: CGPoint(x: rect.minX + rect.width * 0.14, y: rect.maxY - rect.height * 0.14),
            control: CGPoint(x: rect.minX + rect.width * 0.34, y: rect.midY)
        )
        path.closeSubpath()
        return path
    }
}

/// Flying BIP cursor companion that physically launches along a quadratic Bezier arc
/// with a luminous Boreal Aurora comet glow trail to the target `AXFrame`, synced to speech.
///
/// - Interruptible: re-targeting mid-flight starts the new Bezier curve from Bib's live
///   on-screen position (zero teleportation).
/// - Speech-synced: pulses a calm speech-reactive aura around Bib while Phonon/Gradium speaks.
/// - GPU-friendly: runs 60fps `TimelineView` only while actively flying or speaking; settles
///   into a lightweight static view once arrived and silent.
struct FlyingCursorBuddyView: View {
    let targetLocalRect: CGRect
    let screenFrame: CGRect
    let primaryScreenHeight: CGFloat
    let topSafeInset: CGFloat
    let mode: BeamMode
    let isVoiceSpeaking: Bool
    let isTeachMode: Bool
    /// Changes whenever a new beat/target is triggered so even nearby re-targeting triggers a fresh pulse.
    let flightTriggerID: String

    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.bipEyeTheme) private var theme
    @State private var activeFlight: BezierFlightPath?
    @State private var lastRenderedPosition: CGPoint?
    @State private var currentLanding: FlyingBuddyLanding?
    @State private var settledTriggerID: String = ""

    var body: some View {
        let landing = FlyingBuddyLanding.compute(
            for: targetLocalRect,
            screenSize: screenFrame.size,
            topSafeInset: topSafeInset
        )
        let palette = bipPalette
        let ghostPosture: PlovGhostPosture = switch mode {
        case .alert: .alert
        case .done: .happy
        default: .point
        }

        Group {
            if reduceMotion {
                buddyCluster(
                    at: landing.anchor,
                    landing: landing,
                    palette: palette,
                    posture: ghostPosture,
                    bankTilt: 0,
                    speedFactor: 0,
                    speechPulse: isVoiceSpeaking ? 0.65 : 0.0
                )
            } else if needsLiveTimeline {
                TimelineView(.animation(minimumInterval: 1.0 / 60.0)) { timeline in
                    let now = timeline.date.timeIntervalSinceReferenceDate
                    let flight = activeFlight ?? makeInitialFlight(to: landing, now: now)
                    let sample = flight.sample(at: now, reduceMotion: false)
                    let speechPulse: Double = isVoiceSpeaking
                        ? (0.55 + 0.45 * sin(now * 9.5) * 0.5 + 0.25 * sin(now * 14.8))
                        : 0.0

                    ZStack(alignment: .topLeading) {
                        if sample.trailOpacity > 0.01 && sample.trailTrimEnd > sample.trailTrimStart + 0.004 {
                            cometTrailLayer(flight: flight, sample: sample, palette: palette)
                        }

                        buddyCluster(
                            at: sample.position,
                            landing: landing,
                            palette: palette,
                            posture: ghostPosture,
                            bankTilt: sample.bankTiltDegrees,
                            speedFactor: sample.speedFactor,
                            speechPulse: speechPulse
                        )
                    }
                    .onChange(of: sample.isSettled) { _, settled in
                        if settled {
                            lastRenderedPosition = sample.position
                            settledTriggerID = flightTriggerID
                        }
                    }
                }
            } else {
                buddyCluster(
                    at: landing.anchor,
                    landing: landing,
                    palette: palette,
                    posture: ghostPosture,
                    bankTilt: 0,
                    speedFactor: 0,
                    speechPulse: 0
                )
            }
        }
        .frame(width: screenFrame.width, height: screenFrame.height, alignment: .topLeading)
        .allowsHitTesting(false)
        .onAppear {
            launchFlight(to: landing)
        }
        .onChange(of: flightTriggerID) { _, _ in
            let nextLanding = FlyingBuddyLanding.compute(
                for: targetLocalRect,
                screenSize: screenFrame.size,
                topSafeInset: topSafeInset
            )
            launchFlight(to: nextLanding)
        }
        .onChange(of: targetLocalRect) { _, newRect in
            let nextLanding = FlyingBuddyLanding.compute(
                for: newRect,
                screenSize: screenFrame.size,
                topSafeInset: topSafeInset
            )
            if currentLanding?.anchor != nextLanding.anchor {
                launchFlight(to: nextLanding)
            }
        }
    }

    /// BIP's one light: the trail and pointer glow in the eye color; danger turns crimson.
    private var bipPalette: BeamPalette {
        let light: Color = mode == .alert ? BipInk.danger : theme.glow
        let core: Color = mode == .alert ? Color(bipHex: 0xFF6A74) : theme.core
        return BeamPalette(
            primary: light,
            secondary: light,
            tertiary: light,
            highlight: core,
            cycleSeconds: 3.2,
            harmonicSeconds: 5.1,
            isPulsing: false
        )
    }

    private var needsLiveTimeline: Bool {
        if isVoiceSpeaking {
            return true
        }
        if settledTriggerID != flightTriggerID {
            return true
        }
        if let activeFlight {
            let now = Date().timeIntervalSinceReferenceDate
            return !activeFlight.sample(at: now, reduceMotion: false).isSettled
        }
        return true
    }

    private func launchFlight(to landing: FlyingBuddyLanding) {
        let now = Date().timeIntervalSinceReferenceDate
        let origin = resolveLaunchOrigin(to: landing, now: now)
        let safeBounds = ScreenCoordinateMapper.safeOverlayBounds(
            screenSize: screenFrame.size,
            topSafeInset: topSafeInset,
            edgeMargin: 24
        )
        let flight = BezierFlightPath.make(
            from: origin,
            to: landing.anchor,
            safeBounds: safeBounds,
            startedAt: now
        )
        activeFlight = flight
        currentLanding = landing
        lastRenderedPosition = origin
        settledTriggerID = ""
    }

    private func makeInitialFlight(to landing: FlyingBuddyLanding, now: TimeInterval) -> BezierFlightPath {
        let origin = resolveLaunchOrigin(to: landing, now: now)
        let safeBounds = ScreenCoordinateMapper.safeOverlayBounds(
            screenSize: screenFrame.size,
            topSafeInset: topSafeInset,
            edgeMargin: 24
        )
        return BezierFlightPath.make(from: origin, to: landing.anchor, safeBounds: safeBounds, startedAt: now)
    }

    /// Resolves where Bib launches from:
    /// 1. Mid-flight live presentation position (interruptible re-target with zero jump),
    /// 2. Previous resting perch (for fluid step-to-step swoops in Teach Mode),
    /// 3. Current cursor position (when close/active) or top-center notch perch.
    private func resolveLaunchOrigin(to landing: FlyingBuddyLanding, now: TimeInterval) -> CGPoint {
        if let activeFlight {
            let liveSample = activeFlight.sample(at: now, reduceMotion: false)
            if !liveSample.isSettled {
                return liveSample.position
            }
            return activeFlight.destination
        }
        if let lastRenderedPosition {
            return lastRenderedPosition
        }

        // Launch cleanly from the top-center MacBook notch or near the user's live cursor.
        let notchOrigin = CGPoint(x: screenFrame.width * 0.5, y: max(46, topSafeInset + 22))
        let mouseCG = ScreenCoordinateMapper.appKitPointToCGGlobal(
            NSEvent.mouseLocation,
            primaryScreenHeight: primaryScreenHeight
        )
        if let localMouse = ScreenCoordinateMapper.cgPointToOverlayLocal(
            mouseCG,
            screenFrame: screenFrame,
            primaryScreenHeight: primaryScreenHeight
        ) {
            let mouseDist = hypot(localMouse.x - landing.anchor.x, localMouse.y - landing.anchor.y)
            // Use cursor launch when user is within reasonable reach (>70pt so there's a clear swoop arc).
            if mouseDist >= 70 && mouseDist <= 780 {
                return localMouse
            }
        }
        return notchOrigin
    }

    @ViewBuilder
    private func cometTrailLayer(
        flight: BezierFlightPath,
        sample: FlightSample,
        palette: BeamPalette
    ) -> some View {
        let shape = FlightTrailShape(flight: flight)
        let tailGradient = LinearGradient(
            colors: [
                palette.primary.opacity(0.0),
                palette.primary.opacity(0.62),
                palette.secondary.opacity(0.95),
                palette.highlight
            ],
            startPoint: UnitPoint(
                x: max(0, min(1, flight.origin.x / max(1, screenFrame.width))),
                y: max(0, min(1, flight.origin.y / max(1, screenFrame.height)))
            ),
            endPoint: UnitPoint(
                x: max(0, min(1, sample.position.x / max(1, screenFrame.width))),
                y: max(0, min(1, sample.position.y / max(1, screenFrame.height)))
            )
        )

        ZStack {
            // Layer 1: Wide Boreal Aurora outer bloom
            shape
                .trim(from: sample.trailTrimStart, to: sample.trailTrimEnd)
                .stroke(
                    tailGradient,
                    style: StrokeStyle(lineWidth: 14, lineCap: .round, lineJoin: .round)
                )
                .blur(radius: 10)
                .opacity(sample.trailOpacity * 0.35)

            // Layer 2: Vivid chromatic plasma ribbon
            shape
                .trim(from: sample.trailTrimStart, to: sample.trailTrimEnd)
                .stroke(
                    tailGradient,
                    style: StrokeStyle(lineWidth: 3.0, lineCap: .round, lineJoin: .round)
                )
                .blur(radius: 1.2)
                .opacity(sample.trailOpacity * 0.7)

            // Layer 3: Crisp ice-white specular comet filament
            shape
                .trim(from: max(sample.trailTrimStart, sample.trailTrimEnd - 0.18), to: sample.trailTrimEnd)
                .stroke(
                    palette.highlight.opacity(0.95),
                    style: StrokeStyle(lineWidth: 2.0, lineCap: .round)
                )
                .opacity(sample.trailOpacity)

            // Subtle trailing glow orb right behind Bib during peak speed
            if sample.speedFactor > 0.15 {
                let sparkPos = flight.point(at: max(0, sample.progress - 0.06))
                Circle()
                    .fill(palette.highlight)
                    .frame(width: 6, height: 6)
                    .shadow(color: palette.secondary, radius: 8)
                    .opacity(sample.trailOpacity * Double(sample.speedFactor))
                    .position(sparkPos)
            }
        }
    }

    @ViewBuilder
    private func buddyCluster(
        at position: CGPoint,
        landing: FlyingBuddyLanding,
        palette: BeamPalette,
        posture: PlovGhostPosture,
        bankTilt: Double,
        speedFactor: CGFloat,
        speechPulse: Double
    ) -> some View {
        let lookAtTarget = GhostEyeOffset.clamped(
            from: position,
            to: landing.lookTarget,
            trackingRadius: max(80, hypot(targetLocalRect.width, targetLocalRect.height)),
            maxMagnitude: 1.0
        )

        // Position directional pointer tip along the vector from Bib toward the target center.
        let aimAngle = atan2(landing.lookTarget.y - position.y, landing.lookTarget.x - position.x)
        let tipDistance: CGFloat = 23
        let tipOffset = CGSize(
            width: cos(aimAngle) * tipDistance,
            height: sin(aimAngle) * tipDistance
        )

        ZStack {
            // Speech-synced warm/aurora halo ring when Bib is actively speaking at this target.
            if speechPulse > 0.01 {
                Circle()
                    .stroke(palette.primary, lineWidth: 1.5)
                    .frame(width: 48 + CGFloat(speechPulse) * 14, height: 48 + CGFloat(speechPulse) * 14)
                    .blur(radius: 2.5)
                    .opacity(0.24 + speechPulse * 0.42)
            }

            // Luminous Boreal directional pointer chevron aimed dead-center at target.
            // The droplet becomes the pointer: black, hairline rim, BIP's light at the tip.
            FlightPointerTipShape()
                .fill(BipInk.notch)
                .overlay(
                    FlightPointerTipShape()
                        .stroke(palette.highlight.opacity(0.55), lineWidth: 0.9)
                )
                .frame(width: 15, height: 13)
                .rotationEffect(.radians(Double(aimAngle)))
                .shadow(color: palette.primary.opacity(0.55), radius: 5)
                .offset(tipOffset)

            // BIP (black loaf, lidded eyes) with subtle flight bank & speed stretch.
            PlovGhostBuddyView(
                size: isTeachMode ? 40 : 42,
                posture: posture,
                explicitEyeOffset: lookAtTarget,
                tracksGlobalCursor: false,
                animateContinuously: !reduceMotion
            )
            .scaleEffect(
                x: 1.0 + speedFactor * 0.08,
                y: 1.0 - speedFactor * 0.05
            )
            .rotationEffect(.degrees(bankTilt))
        }
        .position(position)
    }
}
