import AppKit
import Observation
import PlovCore
import SwiftUI

/// Placement facts the controller owns and the view draws from.
@MainActor
@Observable
final class BibNotchModel {
    var edge: NotchEdge = .top
    /// The hardware (or simulated) notch this body is joined to when docked, if any.
    var joinedCutout: HardwareCutout?
    /// Active display's hardware (or simulated) cutout used during smooth 0...1 drag morphs.
    var targetCutout: HardwareCutout?
    /// Menu bar height of the display the notch is on (`0` while it is auto-hidden).
    var menuBarDepth: CGFloat = NotchLayout.fallbackMenuBarHeight
    /// True while the pointer is actively dragging BIP.
    var isDragging = false
    /// True while `CADisplayLink` is stepping 60/120 fps drag or settle springs.
    var isSpringDrivingMorph = false
    /// True when BIP's settled resting posture is free-floating outside the notch.
    var isFloating = false
    /// Continuous morph progress: `1.0` = welded in notch/edge, `0.0` = free-floating buddy.
    var dockBlend: CGFloat = 1.0
    /// `0...1` proximity to the top-center magnetic notch field while dragging.
    var magneticProximity: CGFloat = 0
    /// Volume-preserving `(scaleX, scaleY)` squash/stretch factor (`1x1` at rest and under Reduce Motion).
    var squashScale = CGSize(width: 1, height: 1)
    /// Extra downward liquid elongation (pt) while top edge stays welded to `screen.maxY`.
    var tetherExtraDepth: CGFloat = 0
    /// True when BIP rests in the lower ~35% of the screen so cards open above it without clipping.
    var floatingCardsOpenUpward = false
    /// Horizontal room (pt) from `buddyGlobalCenter` to the left/right visible screen margins.
    var floatingScreenRoomLeft: CGFloat = 2000
    var floatingScreenRoomRight: CGFloat = 2000
    /// Global AppKit center of BIP's body so floating eyes can glance subtly toward the pointer.
    var buddyGlobalCenter: CGPoint?
    /// The hover hint card, shown after the pointer rests on the peeked notch.
    var showsHint = false
    /// BIP's settings card, docked under the open deck.
    var showsSettings = false

    var usesFloatingCanvas: Bool {
        isFloating || isSpringDrivingMorph || dockBlend < 0.999
    }

    var panelSize: CGSize {
        NotchLayout.panelSize(for: usesFloatingCanvas ? .top : edge)
    }
}

/// Everything the notch can ask the app to do.
struct BibNotchActions {
    var onApprove: @MainActor () -> Void
    var onAdjust: @MainActor () -> Void
    var onDecline: @MainActor () -> Void
    var onClear: @MainActor () -> Void
    var onTalk: @MainActor () -> Void
    var onType: @MainActor () -> Void
    var onToggleVoice: @MainActor () -> Void
    var onOpenSettings: @MainActor () -> Void = {}
    var onOpenChat: @MainActor () -> Void
    var onCollapse: @MainActor () -> Void
    var onToggleSpicyMode: @MainActor () -> Void = {}
    var onToggleCompareMode: @MainActor () -> Void = {}
    /// Folds a short notch answer back into the notch.
    var onFoldAnswer: @MainActor () -> Void = {}
    /// Grows a short notch answer into the full panel (same conversation).
    var onExpandAnswer: @MainActor () -> Void = {}
    /// Stops BIP's voice mid-answer.
    var onStopSpeaking: @MainActor () -> Void = {}
}

/// Pure view-side derivations, shared by the view and the controller so hit
/// regions always match what is drawn.
@MainActor
enum BibNotchScene {
    static func activity(for state: PlovAppState) -> BibNotchActivity {
        BibNotchActivity.resolve(
            isVoiceListening: state.isVoiceListening,
            isWorking: state.buddyState == .working || state.isCommandSubmitting || state.isApprovalExecuting,
            isVoiceSpeaking: state.isVoiceSpeaking,
            hasPendingApproval: state.pendingApproval != nil,
            hasVisibleTarget: (state.beamMode.isVisible && state.beamMode != .done && state.targetRect != nil)
                || state.hasActiveAnnotations,
            isPaused: state.isPaused
        )
    }

    /// The short answer the notch itself is holding, if any (top edge only; side/bottom edges
    /// and free-floating buddy hand answers to the glass panel).
    static func notchAnswer(state: PlovAppState, model: BibNotchModel) -> BibPanelTurn? {
        guard state.isNotchAnswerVisible, model.edge == .top, !model.isFloating,
              !model.isDragging, !model.isSpringDrivingMorph,
              !state.isGlassPanelOpen, state.pendingApproval == nil, !state.isVoiceListening,
              let turn = state.panelSession.turns.last, turn.role == .bib,
              NotchAnswerLayout.fits(turn.text)
        else { return nil }
        return turn
    }

    static func presentation(state: PlovAppState, model: BibNotchModel) -> NotchPresentation {
        if model.isDragging || model.isSpringDrivingMorph { return .folded }
        if state.isGlassPanelOpen && model.edge == .top && !model.isFloating {
            return activity(for: state).isLive ? .stage : .folded
        }
        if notchAnswer(state: state, model: model) != nil { return .open }
        return NotchPresentation.resolve(dockState: state.notchState, activity: activity(for: state))
    }

    static func plan(for state: PlovAppState) -> PlanPreview? {
        guard let approval = state.pendingApproval else { return nil }
        return PlanPreview.build(
            action: approval.action,
            targetLabel: approval.targetLabel,
            appName: approval.appName,
            text: approval.text,
            keys: approval.keys,
            query: approval.query,
            risk: approval.risk,
            requiresConfirmation: approval.requiresConfirmation,
            safetyReason: approval.safetyReason
        )
    }

    /// Something on screen (or in the speaker) that a Clear pill can take away.
    static func hasClearable(state: PlovAppState) -> Bool {
        state.isVoiceSpeaking
            || state.hasActiveAnnotations
            || (state.beamMode.isVisible && state.targetRect != nil)
    }

    static func showsClearPill(state: PlovAppState, model: BibNotchModel) -> Bool {
        // With the panel open, Clear lives inside the panel instead of overlapping its top.
        guard !model.isDragging, state.pendingApproval == nil, !state.isGlassPanelOpen else { return false }
        return presentation(state: state, model: model) == .stage && hasClearable(state: state)
    }

    /// Side edges have no room for words inside the body, so the stage label
    /// rides in a small card beside it.
    static func showsStageCaption(state: PlovAppState, model: BibNotchModel) -> Bool {
        guard model.edge.isVertical, !model.isFloating, model.dockBlend > 0.5,
              !model.isDragging, !model.isSpringDrivingMorph,
              state.pendingApproval == nil, !state.isGlassPanelOpen
        else { return false }
        return presentation(state: state, model: model) == .stage
    }

    static func showsHintCard(state: PlovAppState, model: BibNotchModel) -> Bool {
        model.showsHint && !model.isDragging && !model.isSpringDrivingMorph && !state.isGlassPanelOpen
            && presentation(state: state, model: model) == .peek
    }

    static func planCardSize(edge: NotchEdge) -> NotchLayout.BodySize {
        let card = NotchLayout.planCardSize
        let tail = NotchLayout.cardTailLength
        return edge.isVertical
            ? NotchLayout.BodySize(length: card.depth, depth: card.length + tail)
            : NotchLayout.BodySize(length: card.length, depth: card.depth + tail)
    }

    static func hintCardSize(edge: NotchEdge) -> NotchLayout.BodySize {
        let tail = NotchLayout.cardTailLength
        return edge.isVertical
            ? NotchLayout.BodySize(length: 98, depth: 170 + tail)
            : NotchLayout.BodySize(length: 318, depth: 74 + tail)
    }

    static func captionCardSize(edge: NotchEdge, withClear: Bool) -> NotchLayout.BodySize {
        let tail = NotchLayout.cardTailLength
        return NotchLayout.BodySize(length: withClear ? 76 : 40, depth: 128 + tail)
    }

    /// The plan card docks at the notch unless the glass panel is open: the panel
    /// then carries the same approval, and one surface per action is enough.
    static func showsPlanCard(state: PlovAppState, model: BibNotchModel) -> Bool {
        !model.isDragging && state.pendingApproval != nil && !state.isGlassPanelOpen
    }

    static func settingsCardSize(edge: NotchEdge) -> NotchLayout.BodySize {
        let tail = NotchLayout.cardTailLength
        return edge.isVertical
            ? NotchLayout.BodySize(length: 214, depth: 336 + tail)
            : NotchLayout.BodySize(length: 336, depth: 214 + tail)
    }

    /// Settings dock under the open deck, unless a plan or permission card needs that spot.
    static func showsSettingsCard(state: PlovAppState, model: BibNotchModel) -> Bool {
        model.showsSettings && !model.isDragging && state.pendingApproval == nil
            && notchAnswer(state: state, model: model) == nil
            && state.voicePermissionIssue == nil
            && presentation(state: state, model: model) == .open
    }

    /// Mic or speech permission missing: the banner docks at the notch, since
    /// that is where the user just tried to talk.
    static func showsPermissionCard(state: PlovAppState, model: BibNotchModel) -> Bool {
        state.voicePermissionIssue != nil && state.pendingApproval == nil && !model.isDragging
    }

    static func permissionCardSize(edge: NotchEdge) -> NotchLayout.BodySize {
        let tail = NotchLayout.cardTailLength
        return edge.isVertical
            ? NotchLayout.BodySize(length: 128, depth: 336 + tail)
            : NotchLayout.BodySize(length: 336, depth: 128 + tail)
    }

    static func clearPillSize(edge: NotchEdge) -> NotchLayout.BodySize {
        let pill = NotchLayout.clearPillSize
        return edge.isVertical
            ? NotchLayout.BodySize(length: pill.height, depth: pill.width)
            : NotchLayout.BodySize(length: pill.width, depth: pill.height)
    }

    struct Regions {
        var body: CGRect
        var planCard: CGRect?
        var clearPill: CGRect?
        var caption: CGRect?
        var hint: CGRect?
        var permission: CGRect?
        var settings: CGRect?
        var bodySize: NotchLayout.BodySize
        var presentation: NotchPresentation
        var morph: BipFloatingMorphMetrics
        var cardDirection: NotchCardDirection

        /// The body and every card docked to it, in panel coordinates.
        var occupied: CGRect {
            [planCard, clearPill, caption, hint, permission, settings]
                .compactMap { $0 }
                .reduce(body) { $0.union($1) }
        }
    }

    static func regions(state: PlovAppState, model: BibNotchModel) -> Regions {
        let edge = model.edge
        let panel = model.panelSize
        let presentation = presentation(state: state, model: model)
        let isTopBridge = state.isGlassPanelOpen && edge == .top && !model.isDragging && !model.isFloating && !model.isSpringDrivingMorph
        let attachedWidth: CGFloat? = {
            guard isTopBridge else { return nil }
            let metrics = BibGlassPanelMetrics()
            let isBar = !state.panelSession.hasTurns
                && !state.panelSession.isAwaitingAnswer
                && !state.isVoiceListening
            return isBar ? metrics.compactWidth : metrics.width(isExpanded: state.panelSession.isExpanded)
        }()
        let answerTurn = notchAnswer(state: state, model: model)
        let answerDepth = answerTurn.map {
            NotchAnswerLayout.depth(for: $0.text, headerBand: model.joinedCutout?.height ?? 0)
        }

        let cutoutForMorph = model.isSpringDrivingMorph ? (model.targetCutout ?? model.joinedCutout) : model.joinedCutout
        let morph = BipFloatingMorphMetrics.resolve(
            edge: edge,
            presentation: presentation,
            cutout: cutoutForMorph,
            dockBlend: model.dockBlend,
            extraTetherDepth: model.tetherExtraDepth,
            isTopPanelBridge: isTopBridge,
            attachedPanelWidth: attachedWidth,
            notchAnswerDepth: answerDepth,
            notchAnswerWidth: NotchAnswerLayout.width
        )

        if model.usesFloatingCanvas {
            let bodyW = morph.bodyWidth
            let bodyH = morph.bodyHeight
            let floatingMargin: CGFloat = 28
            let opensUpward = model.floatingCardsOpenUpward && model.dockBlend < 0.05 && !model.isSpringDrivingMorph
            let localY: CGFloat = opensUpward
                ? (panel.height - bodyH - floatingMargin).rounded()
                : (floatingMargin * (1 - model.dockBlend)).rounded()
            let freeWeight = 1 - model.dockBlend

            func clampedCenterOffset(for width: CGFloat) -> CGFloat {
                let half = width / 2
                var shift: CGFloat = 0
                if half > model.floatingScreenRoomRight {
                    shift = -(half - model.floatingScreenRoomRight)
                } else if half > model.floatingScreenRoomLeft {
                    shift = half - model.floatingScreenRoomLeft
                }
                return shift * freeWeight
            }

            let localX = ((panel.width - bodyW) / 2 + clampedCenterOffset(for: bodyW)).rounded()
            let body = CGRect(x: localX, y: localY, width: bodyW, height: bodyH)
            let bodySize = NotchLayout.BodySize(length: bodyW, depth: bodyH)
            let direction: NotchCardDirection = opensUpward ? .up : .down

            func floatingCardRect(_ card: NotchLayout.BodySize) -> CGRect {
                let cx = ((panel.width - card.length) / 2 + clampedCenterOffset(for: card.length)).rounded()
                let cy = opensUpward
                    ? (body.minY - NotchLayout.cardGap - card.depth).rounded()
                    : (body.maxY + NotchLayout.cardGap).rounded()
                return CGRect(x: cx, y: cy, width: card.length, height: card.depth)
            }

            var regions = Regions(
                body: body,
                bodySize: bodySize,
                presentation: presentation,
                morph: morph,
                cardDirection: direction
            )
            if showsPlanCard(state: state, model: model) {
                regions.planCard = floatingCardRect(planCardSize(edge: .top))
            }
            if showsSettingsCard(state: state, model: model) {
                regions.settings = floatingCardRect(settingsCardSize(edge: .top))
            }
            if showsPermissionCard(state: state, model: model) {
                regions.permission = floatingCardRect(permissionCardSize(edge: .top))
                return regions
            }
            if showsClearPill(state: state, model: model) {
                regions.clearPill = floatingCardRect(clearPillSize(edge: .top))
            }
            if showsHintCard(state: state, model: model) {
                regions.hint = floatingCardRect(hintCardSize(edge: .top))
            }
            return regions
        }

        var bodySize = NotchLayout.bodySize(edge: edge, presentation: presentation, cutout: model.joinedCutout)
        if isTopBridge, let attachedWidth {
            let flare = model.joinedCutout != nil ? NotchLayout.cutoutFilletRadius : NotchLayout.curlRadius
            bodySize = NotchLayout.BodySize(
                length: attachedWidth + 2 * flare,
                depth: model.joinedCutout?.height ?? 28
            )
        } else if let answerDepth {
            bodySize = NotchLayout.BodySize(
                length: NotchAnswerLayout.width,
                depth: answerDepth
            )
        }
        let body = NotchLayout.bodyRect(panelSize: panel, edge: edge, body: bodySize)
        var regions = Regions(
            body: body,
            bodySize: bodySize,
            presentation: presentation,
            morph: morph,
            cardDirection: edge.cardDirection
        )
        if showsPlanCard(state: state, model: model) {
            regions.planCard = NotchLayout.cardRect(
                panelSize: panel, edge: edge, body: bodySize, card: planCardSize(edge: edge)
            )
        }
        if showsSettingsCard(state: state, model: model) {
            regions.settings = NotchLayout.cardRect(
                panelSize: panel, edge: edge, body: bodySize, card: settingsCardSize(edge: edge)
            )
        }
        if showsPermissionCard(state: state, model: model) {
            regions.permission = NotchLayout.cardRect(
                panelSize: panel, edge: edge, body: bodySize, card: permissionCardSize(edge: edge)
            )
            return regions
        }
        if showsStageCaption(state: state, model: model) {
            regions.caption = NotchLayout.cardRect(
                panelSize: panel, edge: edge, body: bodySize,
                card: captionCardSize(edge: edge, withClear: hasClearable(state: state))
            )
        } else if showsClearPill(state: state, model: model) {
            regions.clearPill = NotchLayout.cardRect(
                panelSize: panel, edge: edge, body: bodySize, card: clearPillSize(edge: edge)
            )
        }
        if showsHintCard(state: state, model: model) {
            regions.hint = NotchLayout.cardRect(
                panelSize: panel, edge: edge, body: bodySize, card: hintCardSize(edge: edge)
            )
        }
        return regions
    }
}

/// Bib's home: the black notch, its live voice stage, and the plan card.
struct BibNotchView: View {
    @Bindable var state: PlovAppState
    @Bindable var model: BibNotchModel
    let actions: BibNotchActions

    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.accessibilityReduceTransparency) private var reduceTransparency

    private var activity: BibNotchActivity { BibNotchScene.activity(for: state) }
    private var isTopPanelBridge: Bool {
        state.isGlassPanelOpen && model.edge == .top && !model.isDragging && !model.isFloating && !model.isSpringDrivingMorph
    }

    var body: some View {
        let regions = BibNotchScene.regions(state: state, model: model)
        let presentation = regions.presentation
        let edge = model.edge
        let direction = regions.cardDirection
        // While CADisplayLink is stepping springs every display frame, avoid stacking a second
        // SwiftUI spring on `bodySize` so the shape tracks the 60/120 fps physics with zero lag.
        let discreteMotion = model.isSpringDrivingMorph
            ? nil
            : NotchMotion.respectingReduceMotion(model.isDragging ? NotchMotion.lift : NotchMotion.unfold, reduceMotion)
        let squashAnchor: UnitPoint = model.dockBlend > 0.65 ? .top : .center

        ZStack(alignment: .topLeading) {
            notchBody(regions: regions, presentation: presentation)
                .frame(width: regions.body.width, height: regions.body.height)
                .scaleEffect(
                    x: reduceMotion ? 1 : model.squashScale.width,
                    y: reduceMotion ? 1 : model.squashScale.height,
                    anchor: squashAnchor
                )
                .offset(x: regions.body.minX, y: regions.body.minY)
                .animation(discreteMotion, value: presentation)
                .animation(discreteMotion, value: model.joinedCutout)
                .animation(discreteMotion, value: regions.bodySize)

            if let card = regions.planCard, let plan = BibNotchScene.plan(for: state) {
                NotchPlanCard(
                    plan: plan,
                    direction: direction,
                    isExecuting: state.isApprovalExecuting,
                    errorMessage: state.lastErrorMessage,
                    actions: actions
                )
                .frame(width: card.width, height: card.height)
                .offset(x: card.minX, y: card.minY)
                .transition(cardTransition(direction: direction))
            }

            if let rect = regions.settings {
                NotchSettingsCardSurface(
                    state: state,
                    direction: direction,
                    actions: actions
                )
                .frame(width: rect.width, height: rect.height)
                .offset(x: rect.minX, y: rect.minY)
                .transition(cardTransition(direction: direction))
            }

            if let rect = regions.permission, let issue = state.voicePermissionIssue {
                NotchPermissionCard(state: state, issue: issue, direction: direction)
                    .frame(width: rect.width, height: rect.height)
                    .offset(x: rect.minX, y: rect.minY)
                    .transition(cardTransition(direction: direction))
            }

            if let pill = regions.clearPill {
                NotchClearPill(action: actions.onClear)
                    .frame(width: pill.width, height: pill.height)
                    .offset(x: pill.minX, y: pill.minY)
                    .transition(cardTransition(direction: direction))
            }

            if let caption = regions.caption {
                NotchStageCaption(
                    label: stageLabel,
                    tint: NotchStageIndicator.tint(for: activity, theme: state.eyeTheme),
                    showsClear: BibNotchScene.hasClearable(state: state),
                    direction: direction,
                    onClear: actions.onClear
                )
                .frame(width: caption.width, height: caption.height)
                .offset(x: caption.minX, y: caption.minY)
                .transition(cardTransition(direction: direction))
            }

            if let hint = regions.hint {
                NotchHintCard(
                    direction: direction,
                    isVertical: edge.isVertical && !model.isFloating,
                    isFloating: model.isFloating
                )
                .frame(width: hint.width, height: hint.height)
                .offset(x: hint.minX, y: hint.minY)
                .transition(cardTransition(direction: direction))
                .allowsHitTesting(false)
            }
        }
        .frame(width: model.panelSize.width, height: model.panelSize.height, alignment: .topLeading)
        .animation(NotchMotion.respectingReduceMotion(NotchMotion.glide, reduceMotion), value: regions.planCard != nil)
        .animation(NotchMotion.respectingReduceMotion(NotchMotion.contents, reduceMotion), value: regions.clearPill != nil)
        .animation(NotchMotion.respectingReduceMotion(NotchMotion.contents, reduceMotion), value: regions.caption != nil)
        .animation(NotchMotion.respectingReduceMotion(NotchMotion.contents, reduceMotion), value: regions.hint != nil)
        .animation(NotchMotion.respectingReduceMotion(NotchMotion.glide, reduceMotion), value: regions.permission != nil)
        .animation(NotchMotion.respectingReduceMotion(NotchMotion.glide, reduceMotion), value: regions.settings != nil)
        .environment(\.colorScheme, .dark)
        .environment(\.bipEyeTheme, state.eyeTheme)
        .onChange(of: presentation) { _, newValue in
            if newValue != .open { model.showsSettings = false }
        }
    }

    // MARK: - Body

    private func notchBody(regions: BibNotchScene.Regions, presentation: NotchPresentation) -> some View {
        let morph = regions.morph
        let weld = Double(model.dockBlend)
        let shapeEdge: NotchEdge = model.usesFloatingCanvas ? .top : model.edge
        let shape = NotchShape(
            edge: shapeEdge,
            flareRadius: morph.flareRadius,
            cornerRadius: morph.farCornerRadius,
            bezelHidden: morph.bezelHidden,
            bezelCornerRadius: morph.bezelCornerRadius
        )
        let isDanger = state.pendingApproval?.requiresConfirmation == true || state.beamMode == .alert
        let hasNotchAnswer = BibNotchScene.notchAnswer(state: state, model: model) != nil
        let freeAmount = 1.0 - weld

        return ZStack {
            if isTopPanelBridge {
                // Pure black hardware-notch bridge feeding seamlessly into the glass panel's
                // black top edge (zero horizontal seam line at the window boundary).
                shape.fill(Color.black)
            } else if presentation == .open {
                // Short answer or open notch deck: solid black at the hardware notch melting
                // smoothly into translucent frosted glass refracting the live desktop behind it.
                BipNotchToGlassBackground(
                    edge: shapeEdge,
                    isWeldedToBezel: weld > 0.5,
                    weldAmount: weld,
                    solidNotchFraction: solidNotchFraction(presentation: presentation, bodyDepth: regions.bodySize.depth),
                    backdropLuminance: state.backdropLuminance,
                    backdropTint: state.backdropTint,
                    reduceTransparency: reduceTransparency,
                    flareInset: morph.flareRadius,
                    cornerRadius: max(morph.farCornerRadius, morph.bezelCornerRadius)
                )
                .clipShape(shape)
                .shadow(color: .black.opacity(0.34), radius: 22, y: 8)

                if let cutout = model.joinedCutout, model.edge == .top, weld > 0.7 {
                    // Keep the physical camera cutout center 100% pure black.
                    UnevenRoundedRectangle(bottomLeadingRadius: 8, bottomTrailingRadius: 8, style: .continuous)
                        .fill(Color.black)
                        .frame(width: cutout.width + 8, height: cutout.height)
                        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
                        .opacity(weld)
                }

                BipIridescentRim(
                    shape: shape,
                    weldedEdge: shapeEdge,
                    weldStrength: weld,
                    isFlowing: activity.isLive || state.panelSession.isStreamingBibTurn || hasNotchAnswer,
                    isDanger: isDanger,
                    lineWidth: 1.25,
                    innerGlowWidth: 6.5,
                    bandFade: rimBandFade(bodyDepth: regions.bodySize.depth)
                )
            } else {
                // Folded, peek, stage, or floating buddy: adaptive smoked glass anchored black at the bezel
                // when docked, melting smoothly into a domed floating glass pebble when pulled out.
                BipNotchToGlassBackground(
                    edge: shapeEdge,
                    isWeldedToBezel: weld > 0.5,
                    weldAmount: weld,
                    solidNotchFraction: solidNotchFraction(presentation: presentation, bodyDepth: regions.bodySize.depth),
                    backdropLuminance: state.backdropLuminance,
                    backdropTint: state.backdropTint,
                    reduceTransparency: reduceTransparency,
                    flareInset: morph.flareRadius,
                    cornerRadius: max(morph.farCornerRadius, morph.bezelCornerRadius)
                )
                .overlay {
                    if freeAmount > 0.02 && !reduceTransparency {
                        // Subtle upper glass dome sheen when floating outside the hardware bezel.
                        LinearGradient(
                            colors: [
                                Color.white.opacity(0.14 * freeAmount),
                                state.eyeTheme.glow.opacity(0.05 * freeAmount),
                                .clear
                            ],
                            startPoint: .top,
                            endPoint: .center
                        )
                    }
                }
                .clipShape(shape)
                .shadow(
                    color: .black.opacity(shadowOpacity(for: presentation) + 0.16 * freeAmount + (model.isDragging ? 0.08 : 0)),
                    radius: 8 + 10 * freeAmount + (model.isDragging ? 4 : 0),
                    y: 2 + 5 * freeAmount + (model.isDragging ? 2 : 0)
                )

                if let cutout = model.joinedCutout ?? model.targetCutout,
                   model.edge == .top,
                   model.dockBlend > 0.85 {
                    let maskAlpha = Double(NotchMagneticField.smoothstep(0.85, 0.99, model.dockBlend))
                    UnevenRoundedRectangle(bottomLeadingRadius: 8, bottomTrailingRadius: 8, style: .continuous)
                        .fill(Color.black)
                        .frame(width: cutout.width + 4, height: cutout.height)
                        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
                        .opacity(maskAlpha)
                        .clipShape(shape)
                }

                if activity.isLive || presentation == .peek || isDanger || freeAmount > 0.05 || model.magneticProximity > 0.04 {
                    let isMagneticFlow = model.magneticProximity > 0.08 && !reduceMotion
                    BipIridescentRim(
                        shape: shape,
                        weldedEdge: shapeEdge,
                        weldStrength: weld,
                        isFlowing: activity.isLive || isMagneticFlow,
                        isDanger: isDanger,
                        lineWidth: (activity.isLive || isMagneticFlow) ? 1.15 : 0.92,
                        innerGlowWidth: (activity.isLive || isMagneticFlow) ? 5.2 : 3.4,
                        bandFade: rimBandFade(bodyDepth: regions.bodySize.depth)
                    )
                } else {
                    shape
                        .stroke(rimGradient(bandFade: rimBandFade(bodyDepth: regions.bodySize.depth)), lineWidth: 0.85)
                        .opacity(model.joinedCutout != nil ? 0.45 : rimOpacity(for: presentation))
                }
            }

            bodyContent(presentation: presentation, size: regions.bodySize)
                .clipShape(shape)

            if !isTopPanelBridge && presentation != .open {
                continuousEyesLayer(morph: morph, presentation: presentation)
                    .clipShape(shape)
            }
        }
    }

    /// Points from the bezel a top-welded body keeps pure `#000`: the band at hardware-notch
    /// (menu bar) height, so the body and the camera housing read as one piece of black and the
    /// glass starts only below the menu bar. `nil` off the top edge.
    private func solidBandDepth(bodyDepth: CGFloat) -> CGFloat? {
        NotchLayout.solidBandDepth(
            edge: model.edge,
            cutout: model.joinedCutout,
            menuBarHeight: model.menuBarDepth,
            bodyDepth: max(1, bodyDepth)
        )
    }

    private func solidNotchFraction(presentation: NotchPresentation, bodyDepth: CGFloat) -> CGFloat {
        let depth = max(1, bodyDepth)
        if let band = solidBandDepth(bodyDepth: depth) {
            return min(1, band / depth)
        }
        if presentation == .open {
            return min(0.36, (model.edge.isVertical ? 14 : 26) / depth)
        }
        return (model.joinedCutout != nil || model.targetCutout != nil) ? 0.55 : 0.30
    }

    /// Where the rim fades in, below the black band, so the band never glows.
    private func rimBandFade(bodyDepth: CGFloat) -> ClosedRange<CGFloat>? {
        solidBandDepth(bodyDepth: bodyDepth).map {
            NotchLayout.rimFadeRange(bandDepth: $0, bodyDepth: bodyDepth)
        }
    }

    private func rimGradient(bandFade: ClosedRange<CGFloat>?) -> LinearGradient {
        let tint = NotchStageIndicator.tint(for: activity, theme: state.eyeTheme)
        let start: UnitPoint
        let end: UnitPoint
        switch model.edge {
        case .top: (start, end) = (.top, .bottom)
        case .bottom: (start, end) = (.bottom, .top)
        case .left: (start, end) = (.leading, .trailing)
        case .right: (start, end) = (.trailing, .leading)
        }
        let lit = activity.isLive ? tint.opacity(0.45) : .white.opacity(0.13)
        return LinearGradient(
            stops: [
                .init(color: .white.opacity(0.0), location: 0),
                .init(color: .white.opacity(0.0), location: bandFade?.lowerBound ?? 0),
                .init(color: lit, location: 1)
            ],
            startPoint: start,
            endPoint: end
        )
    }

    private func rimOpacity(for presentation: NotchPresentation) -> Double {
        switch presentation {
        case .folded: 0.7
        case .peek, .stage, .open: 1
        }
    }

    private func shadowOpacity(for presentation: NotchPresentation) -> Double {
        switch presentation {
        case .folded: 0.18
        case .peek, .stage: 0.28
        case .open: 0.42
        }
    }

    private func cornerRadius(for presentation: NotchPresentation) -> CGFloat {
        switch presentation {
        case .folded: model.edge.isVertical ? 11 : 10
        case .peek, .stage: 13
        case .open: 22
        }
    }

    @ViewBuilder
    private func bodyContent(presentation: NotchPresentation, size: NotchLayout.BodySize) -> some View {
        ZStack {
            switch presentation {
            case .folded:
                foldedContent
                    .transition(contentTransition)
            case .peek:
                peekContent
                    .transition(contentTransition)
            case .stage:
                stageContent
                    .transition(contentTransition)
            case .open:
                if let answer = BibNotchScene.notchAnswer(state: state, model: model) {
                    answerContent(answer)
                        .transition(contentTransition)
                } else {
                    openContent
                        .transition(contentTransition)
                }
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }

    private var contentTransition: AnyTransition {
        reduceMotion ? .opacity : .modifier(
            active: NotchBlurFade(progress: 0),
            identity: NotchBlurFade(progress: 1)
        )
    }

    private func cardTransition(direction: NotchCardDirection) -> AnyTransition {
        if reduceMotion { return .opacity }
        let anchor: UnitPoint = switch direction {
        case .down: .top
        case .up: .bottom
        case .trailing: .leading
        case .leading: .trailing
        }
        return .modifier(
            active: NotchCardEmerge(progress: 0, anchor: anchor),
            identity: NotchCardEmerge(progress: 1, anchor: anchor)
        )
    }

    /// Padding that keeps content clear of the flares at both ends and of the
    /// bezel band, in the body's own orientation.
    private var contentInsets: EdgeInsets {
        let ends = (model.joinedCutout != nil ? NotchLayout.cutoutFilletRadius : NotchLayout.curlRadius) + 8
        switch model.edge {
        case .top: return EdgeInsets(top: 1, leading: ends, bottom: 0, trailing: ends)
        case .bottom: return EdgeInsets(top: 0, leading: ends, bottom: 1, trailing: ends)
        case .left: return EdgeInsets(top: ends, leading: 1, bottom: ends, trailing: 0)
        case .right: return EdgeInsets(top: ends, leading: 0, bottom: ends, trailing: 1)
        }
    }

    /// Room kept clear in the middle for the camera when joined to a notch.
    private var cameraGap: CGFloat {
        guard let cutout = model.joinedCutout else { return 6 }
        return cutout.width + 12
    }

    /// The notch is BIP's face: only the lidded eyes show in the black.
    private var eyeMood: BipMood {
        switch activity {
        case .listening: .listening
        case .thinking: .thinking
        case .speaking: .speaking
        case .awaitingApproval: state.pendingApproval?.requiresConfirmation == true ? .danger : .approval
        case .pointing: .pointing
        case .paused: .sleeping
        case .idle: state.beamMode == .done ? .happy : .idle
        }
    }

    private func ghost(size: CGFloat, animates: Bool) -> some View {
        let eyeHeight = size * 0.5
        // Heavy lids hide the top of the eyes; lift them so what shows is optically centered.
        let lid: CGFloat = switch eyeMood {
        case .idle, .smug: 0.45
        case .thinking: 0.38
        case .approval: 0.3
        case .pointing: 0.28
        case .speaking: 0.22
        default: 0
        }
        return BipEyes(
            mood: eyeMood,
            eyeHeight: size * 0.5,
            levelProvider: activity == .listening
                ? { [meter = state.voiceInputLevel] in Double(meter.current) }
                : nil,
            isLive: animates
        )
        .frame(width: size * 1.8, height: size)
        .offset(y: -lid * eyeHeight / 2)
    }

    /// Single persistent `BipEyes` view shared across folded, peek, stage, drag, and free-floating
    /// states so BIP's eyes stay 100% continuous (never destroyed or crossfaded during morphs).
    private func continuousEyesLayer(morph: BipFloatingMorphMetrics, presentation: NotchPresentation) -> some View {
        let size = morph.eyeSize
        let eyeHeight = size * 0.5
        let lid: CGFloat = switch eyeMood {
        case .idle, .smug: 0.45
        case .thinking: 0.38
        case .approval: 0.3
        case .pointing: 0.28
        case .speaking: 0.22
        default: 0
        }
        let animates = presentation != .folded || model.dockBlend < 0.85 || model.isDragging
        return BipEyes(
            mood: eyeMood,
            eyeHeight: eyeHeight,
            levelProvider: activity == .listening
                ? { [meter = state.voiceInputLevel] in Double(meter.current) }
                : nil,
            cursorAnchor: model.dockBlend < 0.5 ? model.buddyGlobalCenter : nil,
            isLive: animates
        )
        .frame(width: size * 1.8, height: size)
        .offset(y: -lid * eyeHeight / 2)
        .position(x: morph.eyeCenter.x, y: morph.eyeCenter.y)
    }

    private func eyeSlotPlaceholder(size: CGFloat) -> some View {
        Color.clear.frame(width: size * 1.8, height: size)
    }

    private var stageLabel: String {
        if activity == .thinking, let progress = state.taskProgress {
            let pct = Int((min(1.0, max(0.0, progress)) * 100.0).rounded())
            let label = state.taskStageLabel?.trimmingCharacters(in: .whitespacesAndNewlines)
            if let label, !label.isEmpty {
                return "\(label) · \(pct)%"
            }
            return "Cutting · \(pct)%"
        }
        if activity == .thinking && state.activeModelTier.uppercased().contains("8B") {
            return "8B · One sec"
        }
        return activity.label
    }

    // MARK: Folded

    @ViewBuilder
    private var foldedContent: some View {
        let dotOpacity = Double(NotchMagneticField.smoothstep(0.72, 0.96, model.dockBlend))
        if model.dockBlend < 0.68 {
            Color.clear
        } else if model.edge.isVertical && !model.usesFloatingCanvas {
            VStack(spacing: 6) {
                eyeSlotPlaceholder(size: 18)
                statusDot.opacity(dotOpacity)
            }
            .padding(contentInsets)
        } else if isTopPanelBridge {
            if let cutout = model.joinedCutout {
                CutoutWings(bodyLength: currentBodyLength, cutout: cutout, insetsFromBody: 22, alignsToOuterEdges: true) {
                    wordmark.opacity(0.75)
                } right: {
                    statusDot
                }
            } else {
                HStack(spacing: 0) {
                    wordmark.opacity(0.75)
                    Spacer(minLength: cameraGap)
                    statusDot.frame(width: 18)
                }
                .padding(.horizontal, 22)
            }
        } else if let cutout = model.joinedCutout ?? (model.isSpringDrivingMorph ? model.targetCutout : nil),
                  model.edge == .top {
            CutoutWings(bodyLength: currentBodyLength, cutout: cutout) {
                eyeSlotPlaceholder(size: 14)
            } right: {
                statusDot.opacity(dotOpacity)
            }
        } else {
            HStack(spacing: 0) {
                eyeSlotPlaceholder(size: 18)
                Spacer(minLength: cameraGap)
                statusDot
                    .frame(width: 18)
                    .opacity(dotOpacity)
            }
            .padding(contentInsets)
        }
    }

    /// The body length being laid out (the target of any running morph).
    private var currentBodyLength: CGFloat {
        BibNotchScene.regions(state: state, model: model).bodySize.length
    }

    private var statusDot: some View {
        let color: Color = switch state.connectionState {
        case .connected: state.eyeTheme.glow.opacity(0.85)
        case .connecting: BipInk.think
        case .disconnected: BipInk.faint
        }
        return Circle()
            .fill(color)
            .frame(width: 5.5, height: 5.5)
            .shadow(color: color.opacity(0.7), radius: 3)
            .accessibilityLabel(state.connectionState.rawValue)
    }

    // MARK: Peek

    @ViewBuilder
    private var peekContent: some View {
        if model.dockBlend < 0.5 {
            HStack(spacing: 7) {
                eyeSlotPlaceholder(size: 22)
                wordmark
                Spacer(minLength: 6)
                NotchKeycap(text: "⌥ Space")
            }
            .padding(.leading, 15)
            .padding(.trailing, 14)
        } else if model.edge.isVertical {
            VStack(spacing: 5) {
                eyeSlotPlaceholder(size: 24)
                Text("BIP")
                    .font(.system(size: 11.5, weight: .bold))
                    .tracking(1)
                    .foregroundStyle(BipInk.bone)
                statusDot
            }
            .padding(contentInsets)
        } else if let cutout = model.joinedCutout {
            CutoutWings(bodyLength: currentBodyLength, cutout: cutout) {
                HStack(spacing: 6) {
                    eyeSlotPlaceholder(size: 20)
                    wordmark
                }
            } right: {
                NotchKeycap(text: "⌥ Space")
            }
        } else {
            HStack(spacing: 7) {
                eyeSlotPlaceholder(size: 22)
                wordmark
                Spacer(minLength: cameraGap)
                NotchKeycap(text: "⌥ Space")
            }
            .padding(contentInsets)
        }
    }

    /// One wordmark size for every horizontal notch state.
    private var wordmark: some View {
        Text("BIP")
            .font(.system(size: 12, weight: .bold))
            .tracking(1.1)
            .foregroundStyle(BipInk.bone)
            .fixedSize()
    }

    // MARK: Stage

    private var stageIndicatorWidth: CGFloat {
        state.taskProgress != nil ? 48 : 34
    }

    @ViewBuilder
    private var stageContent: some View {
        if model.dockBlend < 0.5 {
            HStack(spacing: 8) {
                eyeSlotPlaceholder(size: 22)
                Text(stageLabel)
                    .font(.system(size: 12, weight: .semibold))
                    .foregroundStyle(.white.opacity(0.94))
                    .contentTransition(.opacity)
                    .lineLimit(1)
                    .fixedSize()
                    .animation(NotchMotion.crossfade, value: stageLabel)
                Spacer(minLength: 6)
                NotchStageIndicator(activity: activity, state: state)
                    .frame(width: 34, height: 20)
            }
            .padding(.leading, 15)
            .padding(.trailing, 16)
        } else if model.edge.isVertical {
            VStack(spacing: 10) {
                eyeSlotPlaceholder(size: 24)
                NotchStageIndicator(activity: activity, state: state)
                    .frame(width: state.taskProgress != nil ? 44 : 30, height: 20)
            }
            .padding(contentInsets)
        } else if isTopPanelBridge {
            // The attached glass panel directly underneath carries BIP's Loaf avatar;
            // keep only the quiet wordmark and live waveform in the top bridge band.
            if let cutout = model.joinedCutout {
                CutoutWings(bodyLength: currentBodyLength, cutout: cutout, insetsFromBody: 22, alignsToOuterEdges: true) {
                    wordmark.opacity(0.82)
                } right: {
                    NotchStageIndicator(activity: activity, state: state)
                        .frame(width: stageIndicatorWidth, height: 20)
                }
            } else {
                HStack(spacing: 7) {
                    wordmark.opacity(0.82)
                    Spacer(minLength: cameraGap)
                    NotchStageIndicator(activity: activity, state: state)
                        .frame(width: stageIndicatorWidth, height: 20)
                }
                .padding(.horizontal, 22)
            }
        } else if let cutout = model.joinedCutout {
            // Beside the camera the eyes and the live indicator say it all: no words that
            // could run under the cutout.
            CutoutWings(bodyLength: currentBodyLength, cutout: cutout) {
                eyeSlotPlaceholder(size: 22)
            } right: {
                NotchStageIndicator(activity: activity, state: state)
                    .frame(width: stageIndicatorWidth, height: 20)
            }
            .accessibilityElement(children: .combine)
            .accessibilityLabel(stageLabel)
        } else {
            HStack(spacing: 7) {
                eyeSlotPlaceholder(size: 22)
                Text(stageLabel)
                    .font(.system(size: 12, weight: .semibold))
                    .foregroundStyle(.white.opacity(0.94))
                    .contentTransition(.opacity)
                    .lineLimit(1)
                    .fixedSize()
                    .animation(NotchMotion.crossfade, value: stageLabel)
                Spacer(minLength: cameraGap)
                NotchStageIndicator(activity: activity, state: state)
                    .frame(width: stageIndicatorWidth, height: 20)
            }
            .padding(contentInsets)
        }
    }

    // MARK: Open

    private var openContent: some View {
        let joined = model.joinedCutout
        return VStack(alignment: .leading, spacing: 10) {
            Group {
                if let joined {
                    // Joined to the hardware notch, the header row is the camera band.
                    CutoutWings(bodyLength: currentBodyLength, cutout: joined, insetsFromBody: openHorizontalPadding, alignsToOuterEdges: true) {
                        HStack(spacing: 6) {
                            ghost(size: 22, animates: true)
                            wordmark
                        }
                    } right: {
                        HStack(spacing: 5) {
                            NotchTag(text: state.activeModelTier)
                            NotchTag(text: state.isSpicyMode ? "Spicy" : "Clean")
                        }
                    }
                } else {
                    HStack(spacing: 8) {
                        ghost(size: 26, animates: true)
                        VStack(alignment: .leading, spacing: 1) {
                            wordmark
                            connectionCaption
                        }
                        Spacer(minLength: 8)
                        NotchTag(text: state.activeModelTier)
                        NotchTag(text: state.isSpicyMode ? "Spicy" : "Clean")
                    }
                }
            }
            .frame(height: joined.map { $0.height } ?? 34)

            VStack(alignment: .leading, spacing: 3) {
                if joined != nil {
                    connectionCaption
                }
                Text(openMessage)
                    .font(.system(size: 12.5, weight: .regular))
                    .foregroundStyle(BipInk.bone.opacity(0.9))
                    .lineLimit(2)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .fixedSize(horizontal: false, vertical: true)
            }

            HStack(spacing: 6) {
                NotchDeckButton(symbol: "mic", title: "Talk", isProminent: true, action: actions.onTalk)
                // Side edges are narrow: secondary buttons drop their words there.
                NotchDeckButton(symbol: "text.cursor", title: model.edge.isVertical ? nil : "Ask", action: actions.onOpenChat)
                NotchDeckButton(
                    symbol: state.isVoiceEnabled ? "speaker.wave.2" : "speaker.slash",
                    title: model.edge.isVertical ? nil : (state.isVoiceEnabled ? "Voice" : "Muted"),
                    action: actions.onToggleVoice
                )
                Spacer(minLength: 0)
                NotchDeckButton(
                    symbol: "slider.horizontal.3",
                    title: nil,
                    isActive: model.showsSettings,
                    action: { model.showsSettings.toggle() }
                )
                .accessibilityLabel("Settings")
                NotchDeckButton(symbol: "gearshape.fill", title: nil, action: actions.onOpenSettings)
                    .accessibilityLabel("BIP Settings")
                NotchDeckButton(symbol: collapseSymbol, title: nil, action: actions.onCollapse)
                    .accessibilityLabel("Fold BIP away")
            }
        }
        .padding(.horizontal, openHorizontalPadding)
        .padding(.top, joined == nil ? 12 : 0)
        .padding(.bottom, 12)
        .padding(openEdgeInset)
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: model.edge == .bottom ? .bottomLeading : .topLeading)
    }

    // MARK: Short answer (grows out of the notch)

    private func answerContent(_ turn: BibPanelTurn) -> some View {
        let joined = model.joinedCutout
        let glassParams = BipAdaptiveGlassParameters.resolve(
            backdropLuminance: state.backdropLuminance,
            isWeldedToBezel: true,
            reduceTransparency: reduceTransparency
        )
        return VStack(alignment: .leading, spacing: 0) {
            // Header band: BIP's glowing eyes on the left wing, live voice and close on the right.
            Group {
                if let joined {
                    CutoutWings(bodyLength: NotchAnswerLayout.width, cutout: joined, insetsFromBody: NotchLayout.curlRadius + 18, alignsToOuterEdges: true) {
                        HStack(spacing: 6) {
                            ghost(size: 22, animates: true)
                            wordmark
                        }
                    } right: {
                        answerHeaderControls
                    }
                } else {
                    HStack(spacing: 8) {
                        ghost(size: 22, animates: true)
                        wordmark
                        Spacer(minLength: 8)
                        answerHeaderControls
                    }
                }
            }
            .frame(height: max(joined?.height ?? 0, 30))

            BibRevealingText(
                text: turn.text,
                reveal: turn.reveal,
                isError: turn.isError,
                fontSize: 15.5,
                textShadowOpacity: glassParams.textShadowOpacity
            )
            .lineLimit(NotchAnswerLayout.maxLines)
            .padding(.top, 8)
            .frame(maxWidth: .infinity, alignment: .leading)

            Spacer(minLength: 10)

            HStack(spacing: 8) {
                answerSourceChip
                Spacer(minLength: 6)
                NotchDeckButton(
                    symbol: state.isVoiceSpeaking ? "stop.fill" : (state.isVoiceEnabled ? "speaker.wave.2" : "speaker.slash"),
                    title: nil,
                    isActive: state.isVoiceSpeaking,
                    action: state.isVoiceSpeaking ? actions.onStopSpeaking : actions.onToggleVoice
                )
                .help(state.isVoiceSpeaking ? "Stop speaking" : (state.isVoiceEnabled ? "Mute BIP's voice" : "Unmute BIP's voice"))
                NotchDeckButton(
                    symbol: "arrow.up.left.and.arrow.down.right",
                    title: nil,
                    action: actions.onExpandAnswer
                )
                .help("Open the full conversation")
                .accessibilityLabel("Expand into the full panel")
            }
            .frame(height: 28)
        }
        .padding(.horizontal, NotchLayout.curlRadius + 18)
        .padding(.bottom, 14)
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
    }

    private var answerHeaderControls: some View {
        HStack(spacing: 8) {
            Spacer(minLength: 0)
            if state.isVoiceSpeaking {
                NotchStageIndicator(activity: .speaking, state: state)
                    .frame(width: 30, height: 18)
            }
            Button(action: actions.onFoldAnswer) {
                Image(systemName: "xmark")
                    .font(.system(size: 9.5, weight: .bold))
                    .foregroundStyle(Color.white.opacity(0.84))
                    .frame(width: 22, height: 22)
                    .background(
                        Circle()
                            .fill(Color.white.opacity(0.12))
                            .overlay(Circle().strokeBorder(Color.white.opacity(0.16), lineWidth: 0.6))
                    )
                    .contentShape(Circle())
            }
            .buttonStyle(NotchPressStyle())
            .help("Fold away (Esc)")
            .accessibilityLabel("Fold the answer away")
        }
    }

    private var answerSourceChip: some View {
        let raw = state.modelName ?? ""
        let lower = raw.lowercased()
        let model: String = {
            if raw.isEmpty { return "Qwen3.5-\(state.activeModelTier)" }
            if lower.contains("distil") && lower.contains("2b") { return "BIP 2B · Distil" }
            if lower.contains("distil") && lower.contains("8b") { return "BIP 8B · Distil" }
            if lower.contains("distil") && lower.contains("4b") { return "BIP 4B · Distil" }
            if lower.contains("distil") && lower.contains("0.8b") { return "BIP 0.8B · Distil" }
            return String((raw.split(separator: "/").last.map(String.init) ?? raw)
                .replacingOccurrences(of: ".gguf", with: "")
                .replacingOccurrences(of: "-Q4_K_M", with: "")
                .prefix(22))
        }()
        let isOnline = state.lastAnswerWasOnline
        let isFallback = !isOnline && state.lastCloudFallback
        let iconName = isOnline ? "cloud.fill" : (isFallback ? "wifi.slash" : "lock.fill")
        let onlineLabel = (state.lastSourceLabel?.isEmpty == false)
            ? (state.lastSourceLabel ?? "Online · \(model)")
            : "Online · \(model)"
        let tintColor: Color = isOnline
            ? Color(red: 0.62, green: 0.86, blue: 1.0)
            : (isFallback ? BipInk.think : Color.white.opacity(0.84))
        let fillColor: Color = isOnline
            ? Color(red: 0.28, green: 0.62, blue: 1.0).opacity(0.22)
            : (isFallback ? BipInk.think.opacity(0.16) : Color.black.opacity(0.32))

        return HStack(spacing: 5) {
            Image(systemName: iconName)
                .font(.system(size: 8.5, weight: .bold))
            if isOnline {
                Text(verbatim: onlineLabel)
                    .font(.system(size: 11.5, weight: .semibold))
            } else {
                Text(isFallback ? "Offline fallback" : "On this Mac")
                    .font(.system(size: 11.5))
                Text(model)
                    .font(.system(size: 11, weight: .medium, design: .monospaced))
            }
            if let latency = state.latencyMs {
                Text(BibAnswerText.latencyLabel(milliseconds: latency))
                    .font(.system(size: 11, weight: .medium, design: .monospaced))
                    .foregroundStyle(Color.white.opacity(0.56))
            }
        }
        .foregroundStyle(tintColor)
        .lineLimit(1)
        .padding(.horizontal, 10)
        .frame(height: 24)
        .background(
            Capsule(style: .continuous)
                .fill(fillColor)
                .overlay(Capsule(style: .continuous).strokeBorder(Color.white.opacity(0.16), lineWidth: 0.6))
        )
    }

    private var openHorizontalPadding: CGFloat {
        model.edge.isVertical ? 18 : NotchLayout.curlRadius + 12
    }

    private var connectionCaption: some View {
        Text(connectionLine)
            .font(.system(size: 10.5, weight: .medium))
            .foregroundStyle(BipInk.mute)
            .lineLimit(1)
    }

    private var collapseSymbol: String {
        switch model.edge {
        case .top: "chevron.compact.up"
        case .bottom: "chevron.compact.down"
        case .left: "chevron.compact.left"
        case .right: "chevron.compact.right"
        }
    }

    private var openEdgeInset: EdgeInsets {
        switch model.edge {
        case .top: EdgeInsets(top: 0, leading: 0, bottom: 0, trailing: 0)
        case .bottom: EdgeInsets(top: 0, leading: 0, bottom: 0, trailing: 0)
        case .left: EdgeInsets(top: NotchLayout.curlRadius, leading: 0, bottom: NotchLayout.curlRadius, trailing: 0)
        case .right: EdgeInsets(top: NotchLayout.curlRadius, leading: 0, bottom: NotchLayout.curlRadius, trailing: 0)
        }
    }

    private var connectionLine: String {
        switch state.connectionState {
        case .connected: model.edge.isVertical ? "On this Mac · 0 B" : "On this Mac · 0 bytes to the cloud"
        case .connecting: "Waking up the local engine…"
        case .disconnected: "Local engine offline"
        }
    }

    private var openMessage: String {
        if let speech = state.speech?.trimmingCharacters(in: .whitespacesAndNewlines), !speech.isEmpty {
            return speech
        }
        if let answer = state.commandAnswer?.text, !answer.isEmpty {
            return answer
        }
        return "Ready when you are. Hold ⌥ Space and talk, or tap it to type."
    }
}

// MARK: - Wings

/// Lays content on the two visible wings of a body joined to the hardware notch. Each side
/// gets a fixed box from `NotchLayout.wingMetrics` and is clipped to it, so nothing can ever
/// be drawn under the camera cutout (or within 10 pt of it).
private struct CutoutWings<Left: View, Right: View>: View {
    let bodyLength: CGFloat
    let cutout: HardwareCutout
    /// Horizontal padding the caller already applied around this row (open deck, answer).
    var insetsFromBody: CGFloat = 0
    /// Content sits centered in each wing (balanced either side of the camera); rows that
    /// pair with full-width content below (open deck, answer) align to the outer edges.
    var alignsToOuterEdges: Bool = false
    @ViewBuilder let left: Left
    @ViewBuilder let right: Right

    var body: some View {
        let wings = NotchLayout.wingMetrics(bodyLength: bodyLength, cutoutWidth: cutout.width)
        let wing = max(0, (bodyLength - cutout.width) / 2)
        // Inside a padded row the outer inset is already partly spent by the padding.
        let outerUsed = max(insetsFromBody, wings.outerInset)
        let outer = max(0, outerUsed - insetsFromBody)
        let content = max(0, wing - outerUsed - wings.cutoutClearance)
        HStack(spacing: 0) {
            Color.clear.frame(width: outer)
            left
                .frame(width: content, height: cutout.height, alignment: alignsToOuterEdges ? .leading : .center)
                .clipped()
            Color.clear.frame(width: wings.cutoutClearance * 2 + cutout.width)
            right
                .frame(width: content, height: cutout.height, alignment: alignsToOuterEdges ? .trailing : .center)
                .clipped()
            Color.clear.frame(width: outer)
        }
        .frame(height: cutout.height)
    }
}

// MARK: - Transitions

/// Contents arrive out of a soft blur and leave into one, so a swap inside the
/// moving body reads as one surface changing rather than two layers crossing.
private struct NotchBlurFade: ViewModifier {
    let progress: Double

    func body(content: Content) -> some View {
        content
            .opacity(progress)
            .blur(radius: (1 - progress) * 5)
            .scaleEffect(0.94 + 0.06 * progress)
    }
}

/// Cards grow out of the notch, from the side facing the bezel.
private struct NotchCardEmerge: ViewModifier {
    let progress: Double
    let anchor: UnitPoint

    func body(content: Content) -> some View {
        content
            .opacity(progress)
            .blur(radius: (1 - progress) * 4)
            .scaleEffect(0.86 + 0.14 * progress, anchor: anchor)
    }
}

// MARK: - Settings card

/// BIP's settings, docked under the open deck in frosted adaptive glass.
private struct NotchSettingsCardSurface: View {
    let state: PlovAppState
    let direction: NotchCardDirection
    let actions: BibNotchActions

    @Environment(\.accessibilityReduceTransparency) private var reduceTransparency

    var body: some View {
        let shape = NotchCardShape(direction: direction, cornerRadius: 20)
        ZStack {
            BipNotchToGlassBackground(
                edge: .top,
                isWeldedToBezel: false,
                solidNotchFraction: 0,
                backdropLuminance: state.backdropLuminance,
                backdropTint: state.backdropTint,
                reduceTransparency: reduceTransparency,
                blurInsets: shape.contentInsets,
                cornerRadius: 20
            )
            .clipShape(shape)

            BipIridescentRim(
                shape: shape,
                weldedEdge: nil,
                isFlowing: false,
                isDanger: false,
                lineWidth: 0.9,
                innerGlowWidth: 4.0
            )
            BipNotchSettingsCard(
                state: state,
                onToggleVoice: actions.onToggleVoice,
                onToggleSpicyMode: actions.onToggleSpicyMode,
                onToggleCompareMode: actions.onToggleCompareMode
            )
            .padding(.horizontal, 18)
            .padding(.vertical, 14)
            .padding(shape.contentInsets)
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        }
        .shadow(color: .black.opacity(0.35), radius: 16, y: 6)
    }
}

// MARK: - Small parts

private struct NotchKeycap: View {
    let text: String

    var body: some View {
        Text(text)
            .font(.system(size: 10.5, weight: .semibold))
            .foregroundStyle(BipInk.mute)
            .padding(.horizontal, 6)
            .padding(.vertical, 2.5)
            .background(
                RoundedRectangle(cornerRadius: 5, style: .continuous)
                    .fill(BipInk.ink3)
                    .overlay(RoundedRectangle(cornerRadius: 5, style: .continuous).strokeBorder(BipInk.line, lineWidth: 0.5))
            )
            .fixedSize()
    }
}

private struct NotchTag: View {
    let text: String

    var body: some View {
        Text(text)
            .font(.system(size: 10, weight: .semibold))
            .foregroundStyle(BipInk.mute)
            .padding(.horizontal, 7)
            .padding(.vertical, 3)
            .background(Capsule(style: .continuous).fill(BipInk.ink3))
            .fixedSize()
    }
}

private struct NotchDeckButton: View {
    let symbol: String
    let title: String?
    var isProminent: Bool = false
    var isActive: Bool = false
    let action: @MainActor () -> Void

    @Environment(\.bipEyeTheme) private var theme

    var body: some View {
        Button(action: action) {
            HStack(spacing: 5) {
                Image(systemName: symbol)
                    .font(.system(size: 11, weight: .semibold))
                if let title {
                    Text(title)
                        .fixedSize()
                        .font(.system(size: 11.5, weight: .semibold))
                }
            }
            .foregroundStyle(isProminent ? theme.onAccent : (isActive ? theme.accent : BipInk.bone.opacity(0.85)))
            .padding(.horizontal, title == nil ? 0 : 11)
            .frame(width: title == nil ? 28 : nil, height: 28)
            .background(
                Capsule(style: .continuous)
                    .fill(isProminent ? theme.accent : (isActive ? theme.accent.opacity(0.14) : BipInk.ink2))
                    .overlay(
                        Capsule(style: .continuous)
                            .strokeBorder(isProminent ? Color.clear : (isActive ? theme.accent.opacity(0.45) : BipInk.line), lineWidth: 0.5)
                    )
            )
            .contentShape(Capsule())
        }
        .buttonStyle(NotchPressStyle())
    }
}

/// Immediate press feedback: a quick scale-down on pointer-down.
struct NotchPressStyle: ButtonStyle {
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .scaleEffect(configuration.isPressed && !reduceMotion ? 0.96 : 1)
            .opacity(configuration.isPressed ? 0.85 : 1)
            .animation(.spring(response: 0.2, dampingFraction: 0.8), value: configuration.isPressed)
    }
}

/// Listening, thinking, speaking and approval indicators for the voice stage.
struct NotchStageIndicator: View {
    let activity: BibNotchActivity
    /// The mic level is read per frame inside the timeline (it is lock-backed,
    /// not observable), so only these five bars redraw for it.
    let state: PlovAppState

    /// Perceptual 0...1 loudness from `VoiceInputLevel`.
    private var level: Double { Double(state.voiceInputLevel.current) }

    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    /// One light: every live stage glows in BIP's eye color; approval waits in amber.
    static func tint(for activity: BibNotchActivity, theme: BipEyeTheme) -> Color {
        switch activity {
        case .listening, .thinking, .speaking, .pointing: theme.glow
        case .awaitingApproval: BipInk.think
        case .paused, .idle: BipInk.mute
        }
    }

    var body: some View {
        let tint = state.pendingApproval?.requiresConfirmation == true
            ? BipInk.danger
            : Self.tint(for: activity, theme: state.eyeTheme)
        Group {
            if reduceMotion {
                indicator(time: 0, tint: tint)
            } else {
                TimelineView(.animation(minimumInterval: 1.0 / 30.0)) { timeline in
                    indicator(time: timeline.date.timeIntervalSinceReferenceDate, tint: tint)
                }
                .drawingGroup()
            }
        }
        .accessibilityLabel(activity.label)
    }

    @ViewBuilder
    private func indicator(time: Double, tint: Color) -> some View {
        switch activity {
        case .listening, .speaking:
            waveform(time: time, tint: tint)
        case .thinking:
            if let progress = state.taskProgress {
                progressRing(progress: progress, tint: tint)
            } else {
                thinkingDots(time: time, tint: tint)
            }
        case .awaitingApproval, .pointing:
            beacon(time: time, tint: tint)
        case .idle, .paused:
            Circle().fill(tint).frame(width: 5, height: 5)
        }
    }

    private func waveform(time: Double, tint: Color) -> some View {
        let barCount = 5
        return HStack(alignment: .center, spacing: 2.5) {
            ForEach(0..<barCount, id: \.self) { index in
                Capsule(style: .continuous)
                    .fill(tint)
                    .frame(width: 3, height: barHeight(index: index, time: time))
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }

    private func barHeight(index: Int, time: Double) -> CGFloat {
        let minHeight: CGFloat = 3.5
        let maxHeight: CGFloat = 18
        let phase = Double(index) * 1.27
        // Taller in the middle, like a voice rather than an equaliser.
        let envelope = 0.55 + 0.45 * sin(Double(index + 1) / 6.0 * .pi)
        let energy: Double
        if activity == .listening {
            let mic = min(1, max(0, level))
            let shimmer = 0.5 + 0.5 * sin(time * 11 + phase)
            // A quiet breath even in silence, so an open mic never looks dead.
            let breath = 0.10 * (0.5 + 0.5 * sin(time * 2.6 + phase * 0.8))
            energy = min(1, 0.14 + breath + mic * (0.45 + 0.55 * shimmer))
        } else {
            let primary = 0.5 + 0.5 * sin(time * 7.4 + phase)
            let secondary = 0.6 + 0.4 * sin(time * 3.1 + phase * 0.7)
            energy = 0.18 + 0.82 * primary * secondary
        }
        return minHeight + (maxHeight - minHeight) * CGFloat(energy * envelope)
    }

    private func progressRing(progress: Double, tint: Color) -> some View {
        let clamped = min(1.0, max(0.02, progress))
        let pct = Int((min(1.0, max(0.0, progress)) * 100.0).rounded())
        return HStack(spacing: 4) {
            ZStack {
                Circle()
                    .stroke(tint.opacity(0.24), lineWidth: 2.2)
                Circle()
                    .trim(from: 0, to: clamped)
                    .stroke(tint, style: StrokeStyle(lineWidth: 2.2, lineCap: .round))
                    .rotationEffect(.degrees(-90))
                    .shadow(color: tint.opacity(0.65), radius: 3)
            }
            .frame(width: 14, height: 14)
            Text("\(pct)%")
                .font(.system(size: 9.5, weight: .bold, design: .monospaced))
                .foregroundStyle(.white.opacity(0.92))
                .lineLimit(1)
                .fixedSize()
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }

    private func thinkingDots(time: Double, tint: Color) -> some View {
        HStack(spacing: 4) {
            ForEach(0..<3, id: \.self) { index in
                let wave = 0.5 + 0.5 * sin(time * 5.2 - Double(index) * 0.9)
                Circle()
                    .fill(tint)
                    .frame(width: 5, height: 5)
                    .opacity(0.35 + 0.65 * wave)
                    .scaleEffect(0.8 + 0.35 * wave)
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }

    private func beacon(time: Double, tint: Color) -> some View {
        let pulse = 0.5 + 0.5 * sin(time * 4.0)
        return ZStack {
            Circle()
                .fill(tint.opacity(0.25 * (1 - pulse)))
                .frame(width: 8 + 10 * pulse, height: 8 + 10 * pulse)
            Circle()
                .fill(tint)
                .frame(width: 7, height: 7)
                .shadow(color: tint.opacity(0.8), radius: 4)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }
}

/// HeyClicky-style context pill under the notch: only there while something
/// can be cleared, gone once it is.
private struct NotchClearPill: View {
    let action: @MainActor () -> Void

    var body: some View {
        Button(action: action) {
            HStack(spacing: 5) {
                Image(systemName: "xmark")
                    .font(.system(size: 9, weight: .bold))
                Text("Clear")
                    .font(.system(size: 11.5, weight: .semibold))
            }
            .foregroundStyle(.white.opacity(0.92))
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .background(Capsule(style: .continuous).fill(Color.black))
            .overlay(Capsule(style: .continuous).strokeBorder(.white.opacity(0.14), lineWidth: 0.75))
            .contentShape(Capsule())
        }
        .buttonStyle(NotchPressStyle())
        .accessibilityLabel("Clear what BIP is showing")
    }
}

/// The stage label on a side edge, in a small card beside the notch.
private struct NotchStageCaption: View {
    let label: String
    let tint: Color
    let showsClear: Bool
    let direction: NotchCardDirection
    let onClear: @MainActor () -> Void

    var body: some View {
        let shape = NotchCardShape(direction: direction, cornerRadius: 14)
        ZStack {
            shape.fill(Color.black)
            shape.stroke(.white.opacity(0.10), lineWidth: 0.75)
            VStack(alignment: .leading, spacing: 6) {
                HStack(spacing: 6) {
                    Circle().fill(tint).frame(width: 6, height: 6)
                    Text(label)
                        .font(.system(size: 12, weight: .semibold))
                        .foregroundStyle(.white.opacity(0.94))
                        .lineLimit(1)
                }
                if showsClear {
                    Button(action: onClear) {
                        Text("Clear")
                            .font(.system(size: 11, weight: .semibold))
                            .foregroundStyle(.white.opacity(0.9))
                            .padding(.horizontal, 10)
                            .frame(height: 22)
                            .background(Capsule().fill(BipInk.ink3))
                    }
                    .buttonStyle(NotchPressStyle())
                }
            }
            .padding(.horizontal, 12)
            .padding(shape.contentInsets)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }
}

/// The hover hint, a codenotch-style tooltip with its tail on the notch.
/// The voice permission banner, in the notch's black card.
private struct NotchPermissionCard: View {
    let state: PlovAppState
    let issue: VoicePermissionIssue
    let direction: NotchCardDirection

    var body: some View {
        let shape = NotchCardShape(direction: direction, cornerRadius: 18)
        ZStack {
            shape.fill(Color.black)
            shape.stroke(.white.opacity(0.10), lineWidth: 0.75)
            VoicePermissionBanner(state: state, issue: issue, showsBackground: false)
                .padding(shape.contentInsets)
                .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        }
    }
}

private struct NotchHintCard: View {
    let direction: NotchCardDirection
    let isVertical: Bool
    var isFloating: Bool = false

    var body: some View {
        let shape = NotchCardShape(direction: direction, cornerRadius: 14)
        ZStack {
            shape.fill(Color.black)
            shape.stroke(.white.opacity(0.10), lineWidth: 0.75)
            VStack(alignment: .leading, spacing: 4) {
                Text(isVertical ? "Ask BIP anything" : "Ask BIP anything on your screen")
                    .font(.system(size: 12, weight: .semibold))
                    .foregroundStyle(.white.opacity(0.95))
                    .lineLimit(1)
                Text(isVertical
                     ? "Hold ⌥ Space to talk\nTap it to type\nDrag me anywhere"
                     : (isFloating
                        ? "Hold ⌥ Space to talk · tap to type · drag to notch"
                        : "Hold ⌥ Space to talk · tap it to type · drag me anywhere"))
                    .font(.system(size: 10.5, weight: .medium))
                    .foregroundStyle(BipInk.mute)
                    .lineSpacing(2)
                    .lineLimit(isVertical ? 3 : 1)
                    .fixedSize(horizontal: false, vertical: true)
                // Settings live behind a right-click, so the hint says so.
                Text(isVertical ? "Right-click for Settings" : "Right-click for Brain, Settings and Quit")
                    .font(.system(size: 10.5, weight: .medium))
                    .foregroundStyle(BipInk.faint)
                    .lineLimit(1)
            }
            .padding(.horizontal, 12)
            .padding(.vertical, 8)
            .padding(shape.contentInsets)
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .leading)
        }
    }
}
