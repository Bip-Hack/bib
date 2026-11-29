import CoreGraphics
import Foundation
import PlovCore
import Testing

@Suite("BIP Screen-Edge Glow & Adaptive Notch Glass")
struct BipEdgeGlowTests {
    @Test("Phase resolves listening, thinking, answer collapse, and safety freeze precedence")
    func phaseResolution() {
        // Safety freeze always wins, even when the decorative screen-edge glow toggle is disabled.
        #expect(
            BipEdgeGlowPhase.resolve(
                isEnabled: false,
                hasExpandedThisTurn: false,
                isVoiceListening: true,
                isThinking: true,
                hasAnswerOrPanel: false,
                isSafetyFreeze: true
            ) == .safetyFreeze
        )

        // Toggle off suppresses listening/thinking/collapsing glow.
        #expect(
            BipEdgeGlowPhase.resolve(
                isEnabled: false,
                hasExpandedThisTurn: true,
                isVoiceListening: true,
                isThinking: false,
                hasAnswerOrPanel: false,
                isSafetyFreeze: false
            ) == .idle
        )

        // Listening -> Thinking -> Answer Collapse -> Idle
        #expect(
            BipEdgeGlowPhase.resolve(
                isEnabled: true,
                hasExpandedThisTurn: false,
                isVoiceListening: true,
                isThinking: false,
                hasAnswerOrPanel: false,
                isSafetyFreeze: false
            ) == .listening
        )
        #expect(
            BipEdgeGlowPhase.resolve(
                isEnabled: true,
                hasExpandedThisTurn: true,
                isVoiceListening: false,
                isThinking: true,
                hasAnswerOrPanel: false,
                isSafetyFreeze: false
            ) == .thinking
        )
        #expect(
            BipEdgeGlowPhase.resolve(
                isEnabled: true,
                hasExpandedThisTurn: true,
                isVoiceListening: false,
                isThinking: false,
                hasAnswerOrPanel: true,
                isSafetyFreeze: false
            ) == .collapsing
        )
        // Once collapse completed (hasExpandedThisTurn == false), stays idle while reading the answer.
        #expect(
            BipEdgeGlowPhase.resolve(
                isEnabled: true,
                hasExpandedThisTurn: false,
                isVoiceListening: false,
                isThinking: false,
                hasAnswerOrPanel: true,
                isSafetyFreeze: false
            ) == .idle
        )
    }

    @Test("Kinematics bloom out on listening, flow continuously on thinking, and collapse back to rest on answer")
    func fullTurnKinematics() {
        var k = BipEdgeGlowKinematics()
        #expect(!k.isRendering)

        // 1. Listening for 0.6s (36 frames at 60 fps): blooms to screen perimeter & reacts to mic
        for _ in 0..<36 {
            let p = k.step(
                dt: 1.0 / 60.0,
                isEnabled: true,
                isVoiceListening: true,
                isThinking: false,
                hasAnswerOrPanel: false,
                isSafetyFreeze: false,
                micLevel: 0.7
            )
            #expect(p == .listening)
        }
        #expect(k.isRendering)
        #expect(k.expansion > 0.90)
        #expect(k.visibility > 0.95)
        let listenFlow = k.flowTime

        // 2. Thinking for 0.5s: flows faster without phase jump
        for _ in 0..<30 {
            let p = k.step(
                dt: 1.0 / 60.0,
                isEnabled: true,
                isVoiceListening: false,
                isThinking: true,
                hasAnswerOrPanel: false,
                isSafetyFreeze: false,
                micLevel: 0.0
            )
            #expect(p == .thinking)
        }
        #expect(k.flowTime > listenFlow + 0.45)
        #expect(k.shaderStyleMix > 0.75)

        // 3. Answer arrives: contracts smoothly back to notch/panel and stops rendering (0% idle GPU)
        var settledPhase: BipEdgeGlowPhase = .collapsing
        for _ in 0..<90 {
            settledPhase = k.step(
                dt: 1.0 / 60.0,
                isEnabled: true,
                isVoiceListening: false,
                isThinking: false,
                hasAnswerOrPanel: true,
                isSafetyFreeze: false
            )
        }
        #expect(settledPhase == .idle)
        #expect(!k.isRendering)
        #expect(k.expansion == 0)
        #expect(k.visibility == 0)
    }

    @Test("Interruptible mid-bloom fast answer reverses smoothly from current expansion without jumping")
    func interruptMidBloom() {
        var k = BipEdgeGlowKinematics()
        for _ in 0..<8 {
            k.step(
                dt: 1.0 / 60.0,
                isEnabled: true,
                isVoiceListening: false,
                isThinking: true,
                hasAnswerOrPanel: false,
                isSafetyFreeze: false
            )
        }
        let midExpansion = k.expansion
        #expect(midExpansion > 0.1 && midExpansion < 0.9)

        // Answer lands immediately at frame 9
        let nextPhase = k.step(
            dt: 1.0 / 60.0,
            isEnabled: true,
            isVoiceListening: false,
            isThinking: false,
            hasAnswerOrPanel: true,
            isSafetyFreeze: false
        )
        #expect(nextPhase == .collapsing)
        // No teleport to 1.0 or 0.0 on the transition frame
        #expect(abs(k.expansion - midExpansion) < 0.12)
    }

    @Test("Reduce Motion crossfades statically with zero spatial sweep")
    func reduceMotionBehavior() {
        var k = BipEdgeGlowKinematics()
        for _ in 0..<15 {
            k.step(
                dt: 1.0 / 60.0,
                isEnabled: true,
                isVoiceListening: true,
                isThinking: false,
                hasAnswerOrPanel: false,
                isSafetyFreeze: false,
                reduceMotion: true
            )
        }
        #expect(k.expansion == 1.0)
        #expect(k.flowTime == 0.0)
        #expect(k.visibility > 0.95)

        for _ in 0..<15 {
            k.step(
                dt: 1.0 / 60.0,
                isEnabled: true,
                isVoiceListening: false,
                isThinking: false,
                hasAnswerOrPanel: true,
                isSafetyFreeze: false,
                reduceMotion: true
            )
        }
        #expect(!k.isRendering)
    }

    @Test("Glow anchor & origin rect adapt across notch, non-notch, and all four docked edges", arguments: NotchEdge.allCases)
    func geometryOnAllEdges(edge: NotchEdge) {
        let screen = CGSize(width: 1920, height: 1080)
        let geom = BipGlowGeometry.resolve(
            screenSize: screen,
            notchLocalRect: nil,
            panelLocalRect: nil,
            edge: edge,
            prefersPanelTarget: false
        )
        #expect(CGRect(origin: .zero, size: screen).contains(geom.originRect))
        switch edge {
        case .top: #expect(geom.normalizedAnchor.y == 0)
        case .bottom: #expect(geom.normalizedAnchor.y == 1)
        case .left: #expect(geom.normalizedAnchor.x == 0)
        case .right: #expect(geom.normalizedAnchor.x == 1)
        }
        let atNotch = geom.interpolatedRect(screenSize: screen, expansion: 0)
        let atScreen = geom.interpolatedRect(screenSize: screen, expansion: 1)
        #expect(atNotch.rect == geom.originRect)
        #expect(atScreen.rect.width > 1900 && atScreen.rect.height > 1060)
    }

    @Test("Adaptive glass keeps solid black notch weld and boosts contrast scrim on bright wallpapers")
    func adaptiveGlassContrast() {
        let dark = BipAdaptiveGlassParameters.resolve(backdropLuminance: 0.06, isWeldedToBezel: true)
        let light = BipAdaptiveGlassParameters.resolve(backdropLuminance: 0.92, isWeldedToBezel: true)

        #expect(dark.bezelBlackOpacity == 1.0)
        #expect(light.bezelBlackOpacity == 1.0)
        // Bright desktop gets deeper scrim & stronger text shadow for legibility; dark desktop gets higher frost lift.
        #expect(light.midScrimOpacity > dark.midScrimOpacity)
        #expect(light.bottomScrimOpacity > dark.bottomScrimOpacity)
        #expect(light.textShadowOpacity > dark.textShadowOpacity)
        #expect(dark.frostLiftOpacity > light.frostLiftOpacity)

        let solid = BipAdaptiveGlassParameters.resolve(backdropLuminance: 0.5, isWeldedToBezel: true, reduceTransparency: true)
        #expect(solid.bottomScrimOpacity >= 0.90)

        // Continuous weldAmount (0 -> 1) smoothly interpolates floating glass into pure #000000 notch black.
        let freeGlass = BipAdaptiveGlassParameters.resolve(backdropLuminance: 0.35, isWeldedToBezel: false, weldAmount: 0.0)
        let halfWeld = BipAdaptiveGlassParameters.resolve(backdropLuminance: 0.35, isWeldedToBezel: false, weldAmount: 0.5)
        let fullWeld = BipAdaptiveGlassParameters.resolve(backdropLuminance: 0.35, isWeldedToBezel: true, weldAmount: 1.0)
        #expect(freeGlass.bezelBlackOpacity < halfWeld.bezelBlackOpacity)
        #expect(halfWeld.bezelBlackOpacity < fullWeld.bezelBlackOpacity)
        #expect(fullWeld.bezelBlackOpacity == 1.0)
    }

    @Test("Floating buddy glow geometry anchors bloom at BIP's free screen position")
    func floatingBuddyGlowAnchor() {
        let screen = CGSize(width: 1728, height: 1117)
        let floatingRect = CGRect(x: 1240, y: 680, width: 64, height: 46)
        let geom = BipGlowGeometry.resolve(
            screenSize: screen,
            notchLocalRect: floatingRect,
            panelLocalRect: nil,
            edge: .top,
            prefersPanelTarget: false,
            isFloatingFreely: true
        )
        #expect(geom.originRect == floatingRect)
        #expect(abs(geom.normalizedAnchor.x - (floatingRect.midX / screen.width)) < 0.001)
        #expect(abs(geom.normalizedAnchor.y - (floatingRect.midY / screen.height)) < 0.001)
    }

    @Test("Settings screenEdgeGlowEnabled defaults to true and decodes older payloads cleanly")
    func settingsPersistenceAndMigration() throws {
        let defaults = BibSettings()
        #expect(defaults.screenEdgeGlowEnabled == true)

        var disabled = BibSettings()
        disabled.screenEdgeGlowEnabled = false
        let encoded = try JSONEncoder().encode(disabled)
        let decoded = try JSONDecoder().decode(BibSettings.self, from: encoded)
        #expect(decoded.screenEdgeGlowEnabled == false)

        // Legacy payload missing `screenEdgeGlowEnabled` defaults to true.
        let legacyJSON = Data(#"{"placement":"notch","spicyMode":true}"#.utf8)
        let migrated = try JSONDecoder().decode(BibSettings.self, from: legacyJSON)
        #expect(migrated.screenEdgeGlowEnabled == true)
    }

    @Test("Footer reserves dedicated waveform lane height when follow-up bar and waveform coexist")
    func waveformDedicatedFooterLane() {
        let metrics = BibGlassPanelMetrics()
        let base = metrics.effectiveFooterHeight(showsFollowUpBar: true, showsWaveform: false)
        let voiceOnly = metrics.effectiveFooterHeight(showsFollowUpBar: false, showsWaveform: true)
        let stacked = metrics.effectiveFooterHeight(showsFollowUpBar: true, showsWaveform: true)

        #expect(base == metrics.footerHeight)
        #expect(voiceOnly == metrics.footerHeight)
        #expect(stacked == metrics.footerHeight + metrics.stackedWaveformLaneHeight)
        #expect(
            metrics.conversationHeight(contentHeight: 220, isExpanded: false, visibleScreenHeight: 1000, extraChrome: stacked - base)
                > metrics.conversationHeight(contentHeight: 220, isExpanded: false, visibleScreenHeight: 1000)
        )
    }
}
