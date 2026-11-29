import AppKit
import Metal
import PlovCore
import QuartzCore
import simd
import SwiftUI

/// Screen-edge multicolor prism glow anchored to BIP's notch / dock position:
/// - **Listening**: blooms smoothly outward from BIP's notch/dock anchor around the display
///   edges and breathes with live microphone loudness.
/// - **Thinking**: flows continuously around the screen perimeter.
/// - **Answer**: collapses smoothly from the screen perimeter back into BIP's notch / glass
///   answer panel as its own iridescent rim takes over.
/// - **Safety Freeze**: yields cleanly to the dedicated crimson perimeter lock (`BorderBeamView`).
///
/// Rendered at 60/120 fps via a single-pass `CAMetalLayer` analytical SDF shader driven by
/// `CADisplayLink` (zero per-frame SwiftUI layout, zero offscreen blur passes, `0%` GPU/CPU
/// while idle, and strictly click-through).
struct BipScreenEdgeGlowView: View {
    let screenSize: CGSize
    let isEnabled: Bool
    let isVoiceListening: Bool
    let isLassoVisible: Bool
    let isThinking: Bool
    let hasAnswerOrPanel: Bool
    let isSafetyFreeze: Bool
    let notchLocalRect: CGRect?
    var notchSilhouette: NotchSilhouette? = nil
    let panelLocalRect: CGRect?
    let edge: NotchEdge
    var isFloatingFreely: Bool = false
    let theme: BipEyeTheme
    let voiceLevel: VoiceInputLevel

    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.bipSnapshotTime) private var snapshotTime

    var body: some View {
        Group {
            if let snapshotTime {
                snapshotCanvas(at: snapshotTime)
            } else {
                BipMetalEdgeGlowRepresentable(
                    screenSize: screenSize,
                    isEnabled: isEnabled,
                    isVoiceListening: isVoiceListening,
                    isLassoVisible: isLassoVisible,
                    isThinking: isThinking,
                    hasAnswerOrPanel: hasAnswerOrPanel,
                    isSafetyFreeze: isSafetyFreeze,
                    notchLocalRect: notchLocalRect,
                    notchSilhouette: notchSilhouette,
                    panelLocalRect: panelLocalRect,
                    edge: edge,
                    isFloatingFreely: isFloatingFreely,
                    theme: theme,
                    reduceMotion: reduceMotion,
                    voiceLevel: voiceLevel
                )
            }
        }
        .frame(width: screenSize.width, height: screenSize.height)
        .allowsHitTesting(false)
    }

    /// Deterministic pure-SwiftUI fallback used only by `--bip-snapshots` (`ImageRenderer`).
    @ViewBuilder
    private func snapshotCanvas(at time: Double) -> some View {
        let phase = BipEdgeGlowPhase.resolve(
            isEnabled: isEnabled,
            hasExpandedThisTurn: isVoiceListening || isThinking,
            isVoiceListening: isVoiceListening,
            isLassoVisible: isLassoVisible,
            isThinking: isThinking,
            hasAnswerOrPanel: hasAnswerOrPanel,
            isSafetyFreeze: isSafetyFreeze
        )
        if phase == .listening || phase == .thinking {
            let insetRect = CGRect(origin: .zero, size: screenSize).insetBy(dx: 2.5, dy: 2.5)
            let shape = RoundedRectangle(cornerRadius: 16, style: .continuous)
            let spin = Angle.degrees((time * (phase == .thinking ? 48 : 20)).truncatingRemainder(dividingBy: 360))
            let grad = AngularGradient(
                gradient: Gradient(stops: BipIridescentPalette.stops(theme: theme, intensity: 1.0)),
                center: .center,
                angle: spin
            )
            ZStack {
                shape
                    .strokeBorder(grad, lineWidth: 26)
                    .blur(radius: 18)
                    .opacity(0.55)
                shape
                    .strokeBorder(grad, lineWidth: 8)
                    .blur(radius: 5)
                    .opacity(0.82)
                shape
                    .strokeBorder(grad, lineWidth: 2.2)
                    .opacity(0.95)
            }
            .frame(width: insetRect.width, height: insetRect.height)
            .position(x: screenSize.width / 2, y: screenSize.height / 2)
        }
    }
}

// MARK: - AppKit + CAMetalLayer Host

private struct BipMetalEdgeGlowRepresentable: NSViewRepresentable {
    let screenSize: CGSize
    let isEnabled: Bool
    let isVoiceListening: Bool
    let isLassoVisible: Bool
    let isThinking: Bool
    let hasAnswerOrPanel: Bool
    let isSafetyFreeze: Bool
    let notchLocalRect: CGRect?
    let notchSilhouette: NotchSilhouette?
    let panelLocalRect: CGRect?
    let edge: NotchEdge
    let isFloatingFreely: Bool
    let theme: BipEyeTheme
    let reduceMotion: Bool
    let voiceLevel: VoiceInputLevel

    func makeNSView(context: Context) -> BipMetalEdgeGlowNSView {
        let view = BipMetalEdgeGlowNSView(
            frame: CGRect(origin: .zero, size: screenSize),
            voiceLevel: voiceLevel
        )
        applyInputs(to: view)
        return view
    }

    func updateNSView(_ nsView: BipMetalEdgeGlowNSView, context: Context) {
        if nsView.frame.size != screenSize {
            nsView.frame = CGRect(origin: .zero, size: screenSize)
        }
        applyInputs(to: nsView)
    }

    private func applyInputs(to view: BipMetalEdgeGlowNSView) {
        view.updateInputs(
            BipMetalEdgeGlowNSView.Inputs(
                screenSize: screenSize,
                isEnabled: isEnabled,
                isVoiceListening: isVoiceListening,
                isLassoVisible: isLassoVisible,
                isThinking: isThinking,
                hasAnswerOrPanel: hasAnswerOrPanel,
                isSafetyFreeze: isSafetyFreeze,
                notchLocalRect: notchLocalRect,
                notchSilhouette: notchSilhouette,
                panelLocalRect: panelLocalRect,
                edge: edge,
                isFloatingFreely: isFloatingFreely,
                theme: theme,
                reduceMotion: reduceMotion
            )
        )
    }
}

/// 112-byte 16-byte-aligned uniform block shared identically with the Metal shader.
private struct BipMetalGlowUniforms {
    var geom0: SIMD4<Float>          // (screenW, screenH, cornerRadius, expansion)
    var ringRect: SIMD4<Float>       // (minX, minY, width, height) in top-left points
    var anchorAndMotion: SIMD4<Float> // (anchorNormX, anchorNormY, visibility, flowTime)
    var style: SIMD4<Float>          // (voiceLevel, styleMix, isCollapsing, reduceMotion)
    var themeAccent: SIMD4<Float>    // (r, g, b, 1)
    var bodyMask: SIMD4<Float>       // BIP's body (minX, minY, width, height) in top-left points
    var bodyMaskStyle: SIMD4<Float>  // (unused, isEnabled, 0, 0); coverage comes from texture(0)
}

/// Shared compiled Metal pipeline state across screens so shader compilation happens once (~6 ms).
@MainActor
private final class BipMetalGlowPipeline {
    static let shared = BipMetalGlowPipeline()

    let device: (any MTLDevice)?
    let commandQueue: (any MTLCommandQueue)?
    let pipelineState: (any MTLRenderPipelineState)?
    /// 1x1 zero coverage bound while no body is on this screen, so texture(0) is never unbound.
    let emptyCoverage: (any MTLTexture)?

    private init() {
        guard let dev = MTLCreateSystemDefaultDevice(),
              let queue = dev.makeCommandQueue()
        else {
            self.device = nil
            self.commandQueue = nil
            self.pipelineState = nil
            self.emptyCoverage = nil
            return
        }
        self.device = dev
        self.commandQueue = queue
        let emptyDescriptor = MTLTextureDescriptor.texture2DDescriptor(
            pixelFormat: .r8Unorm,
            width: 1,
            height: 1,
            mipmapped: false
        )
        emptyDescriptor.usage = .shaderRead
        let empty = dev.makeTexture(descriptor: emptyDescriptor)
        var zero: UInt8 = 0
        empty?.replace(region: MTLRegionMake2D(0, 0, 1, 1), mipmapLevel: 0, withBytes: &zero, bytesPerRow: 1)
        self.emptyCoverage = empty

        do {
            let library = try dev.makeLibrary(source: Self.shaderSource, options: nil)
            let desc = MTLRenderPipelineDescriptor()
            desc.vertexFunction = library.makeFunction(name: "bipEdgeGlowVertex")
            desc.fragmentFunction = library.makeFunction(name: "bipEdgeGlowFragment")
            if let attachment = desc.colorAttachments[0] {
                attachment.pixelFormat = .bgra8Unorm
                attachment.isBlendingEnabled = true
                attachment.rgbBlendOperation = .add
                attachment.alphaBlendOperation = .add
                attachment.sourceRGBBlendFactor = .one
                attachment.destinationRGBBlendFactor = .oneMinusSourceAlpha
                attachment.sourceAlphaBlendFactor = .one
                attachment.destinationAlphaBlendFactor = .oneMinusSourceAlpha
            }
            self.pipelineState = try dev.makeRenderPipelineState(descriptor: desc)
        } catch {
            self.pipelineState = nil
        }
    }

    private static let shaderSource = """
    #include <metal_stdlib>
    using namespace metal;

    struct BipMetalGlowUniforms {
        float4 geom0;
        float4 ringRect;
        float4 anchorAndMotion;
        float4 style;
        float4 themeAccent;
        float4 bodyMask;
        float4 bodyMaskStyle;
    };

    struct VertexOut {
        float4 position [[position]];
        float2 uv;
    };

    vertex VertexOut bipEdgeGlowVertex(uint vid [[vertex_id]]) {
        const float2 positions[4] = {
            float2(-1.0, -1.0),
            float2( 1.0, -1.0),
            float2(-1.0,  1.0),
            float2( 1.0,  1.0)
        };
        float2 pos = positions[vid];
        VertexOut out;
        out.position = float4(pos, 0.0, 1.0);
        // Convert clip space (-1..1 bottom-up) to top-left normalized coordinates (0..1)
        out.uv = float2(pos.x * 0.5 + 0.5, 0.5 - pos.y * 0.5);
        return out;
    }

    static inline float sdRoundedBox(float2 p, float2 halfSize, float radius) {
        float r = min(radius, min(halfSize.x, halfSize.y));
        float2 q = abs(p) - (halfSize - float2(r));
        return length(max(q, 0.0)) + min(max(q.x, q.y), 0.0) - r;
    }

    static inline float3 bipPrismPalette(float phase, float3 themeGlow) {
        // 6-stop smooth periodic prism spectrum harmonized with BIP's eye theme
        const float3 c0 = float3(0.41, 0.87, 1.00); // Glacial Cyan
        const float3 c1 = float3(0.49, 0.54, 1.00); // Periwinkle Indigo
        const float3 c2 = float3(0.87, 0.53, 1.00); // Soft Rose-Orchid
        const float3 c3 = mix(float3(1.00, 0.76, 0.55), themeGlow, 0.55); // Warm Theme/Champagne
        const float3 c4 = float3(0.48, 0.96, 0.87); // Mint Ice
        const float3 c5 = float3(0.88, 0.95, 1.00); // Pearl Mist

        float t = fract(phase) * 6.0;
        int idx = int(floor(t));
        float f = smoothstep(0.0, 1.0, fract(t));
        if (idx == 0) return mix(c0, c1, f);
        if (idx == 1) return mix(c1, c2, f);
        if (idx == 2) return mix(c2, c3, f);
        if (idx == 3) return mix(c3, c4, f);
        if (idx == 4) return mix(c4, c5, f);
        return mix(c5, c0, f);
    }

    fragment float4 bipEdgeGlowFragment(
        VertexOut in [[stage_in]],
        constant BipMetalGlowUniforms &u [[buffer(0)]],
        texture2d<float> bodyCoverage [[texture(0)]]
    ) {
        float2 screenSize = u.geom0.xy;
        float cornerRadius = u.geom0.z;
        float expansion = clamp(u.geom0.w, 0.0, 1.05);
        float visibility = clamp(u.anchorAndMotion.z, 0.0, 1.0);
        if (visibility <= 0.001) {
            return float4(0.0);
        }

        float2 p = in.uv * screenSize;
        float2 center = screenSize * 0.5;
        float2 halfSize = max(screenSize * 0.5 - float2(2.0), float2(4.0));

        // Always hug the display perimeter: bloom and collapse wrap smoothly along the screen
        // bezel from/into BIP's notch anchor, never drawing a box across open windows.
        float d = sdRoundedBox(p - center, halfSize, cornerRadius);
        if (d < -102.0 || d > 32.0) {
            return float4(0.0);
        }

        float flowTime = u.anchorAndMotion.w;
        float voiceLevel = clamp(u.style.x, 0.0, 1.0);
        float styleMix = clamp(u.style.y, 0.0, 1.0);
        float reduceMotion = u.style.w;

        // Directional arc wrap along the screen perimeter out from (bloom) and back into (collapse) BIP's notch/dock anchor
        float waveFront = 1.0;
        if (reduceMotion < 0.5 && expansion < 0.992) {
            float2 anchorPt = u.anchorAndMotion.xy * screenSize;
            float2 farCorner = max(anchorPt, screenSize - anchorPt);
            float maxDist = max(length(farCorner), 1.0);
            float distNorm = length(p - anchorPt) / maxDist;
            waveFront = smoothstep(distNorm - 0.22, distNorm + 0.05, expansion * 1.16);
        }
        if (waveFront <= 0.001) {
            return float4(0.0);
        }

        float2 rel = p - center;
        float angle = atan2(rel.y, rel.x) * 0.15915494 + 0.5;
        // Integer angular harmonics (1x and -2x) ensure C-infinity continuity across the atan2 branch cut
        float primaryPhase = angle + (reduceMotion > 0.5 ? 0.08 : flowTime * 0.22);
        float counterPhase = -angle * 2.0 + (reduceMotion > 0.5 ? 0.41 : flowTime * 0.15) + 0.31;

        float3 colPrimary = bipPrismPalette(primaryPhase, u.themeAccent.xyz);
        float3 colCounter = bipPrismPalette(counterPhase, u.themeAccent.xyz);
        float3 prismCol = mix(colPrimary, colCounter, 0.34);

        // Calm dual-harmonic breath during listening, flowing double-crest ribbon during thinking
        float breath = reduceMotion > 0.5
            ? 0.92
            : (0.86 + 0.14 * (0.65 * sin(flowTime * 3.1) + 0.35 * sin(flowTime * 1.9 + 1.1)));
        float voiceBoost = (1.0 - styleMix) * voiceLevel * 0.40;
        float pulse = breath + voiceBoost;

        float crestWave = 0.5 + 0.5 * sin((angle * 2.0 - flowTime * 0.42) * 6.2831853);
        float flowMod = reduceMotion > 0.5
            ? 0.92
            : mix(0.86 + 0.14 * crestWave, 0.50 + 0.62 * crestWave, styleMix);

        float tipTaper = 0.62 + 0.38 * waveFront;
        // Layer 1: Wide soft inward ambient screen-edge wash tapering smoothly to 0 before d = -96
        float washSpan = (24.0 + 13.0 * voiceLevel) * tipTaper;
        float inwardTaper = smoothstep(-96.0, -10.0, d);
        float inward = (d <= 4.0)
            ? exp(-max(0.0, -d) / washSpan) * smoothstep(5.0, -1.0, d) * inwardTaper
            : 0.0;

        // Layer 2: Luminous prism ribbon hugging the contour
        float midSpan = (7.8 + 3.2 * voiceLevel) * tipTaper;
        float midRibbon = exp(-abs(d) / midSpan);

        // Layer 3: Crisp specular pearl core hairline
        float coreRim = exp(-abs(d) / 1.55);

        float3 pearlCore = mix(prismCol, float3(1.0), 0.62);
        float envGain = visibility * waveFront * pulse;
        float wInward = inward * 0.24 * envGain;
        float wMid = midRibbon * 0.46 * flowMod * envGain;
        float wCore = coreRim * 0.72 * flowMod * envGain;

        // Soft luminous premultiplied emission: glows vibrantly on dark backgrounds and tints
        // light backgrounds cleanly while keeping menu bar glyphs legible at peak voice energy.
        float3 premulRGB = prismCol * (wInward + wMid) + pearlCore * wCore;
        float premulAlpha = clamp(wInward * 0.42 + wMid * 0.58 + wCore * 0.76, 0.0, 0.90);

        // Never paint over BIP's own body: this window sits above the notch, and glow across
        // the black band would grey it out next to the camera housing. Coverage is the body's
        // own outline rasterized at drawable scale, so the cut follows its flares exactly.
        if (u.bodyMaskStyle.y > 0.5) {
            float2 local = (p - u.bodyMask.xy) / max(u.bodyMask.zw, float2(1.0));
            if (all(local >= 0.0) && all(local <= 1.0)) {
                constexpr sampler coverageSampler(filter::linear, address::clamp_to_zero);
                float outside = 1.0 - bodyCoverage.sample(coverageSampler, local).r;
                premulRGB *= outside;
                premulAlpha *= outside;
            }
        }
        return float4(min(premulRGB, float3(0.92)), premulAlpha);
    }
    """
}

@MainActor
private final class BipMetalEdgeGlowNSView: NSView {
    struct Inputs: Equatable {
        var screenSize: CGSize
        var isEnabled: Bool
        var isVoiceListening: Bool
        var isLassoVisible: Bool
        var isThinking: Bool
        var hasAnswerOrPanel: Bool
        var isSafetyFreeze: Bool
        var notchLocalRect: CGRect?
        var notchSilhouette: NotchSilhouette?
        var panelLocalRect: CGRect?
        var edge: NotchEdge
        var isFloatingFreely: Bool
        var theme: BipEyeTheme
        var reduceMotion: Bool
    }

    private let metalLayer = CAMetalLayer()
    private let voiceLevel: VoiceInputLevel
    private var inputs: Inputs?
    private var kinematics = BipEdgeGlowKinematics()
    private var displayLink: CADisplayLink?
    private var displayTick: NotchDisplayTick?
    private var lastTimestamp: CFTimeInterval?
    private var bodyCoverage: (any MTLTexture)?

    init(frame frameRect: NSRect, voiceLevel: VoiceInputLevel) {
        self.voiceLevel = voiceLevel
        super.init(frame: frameRect)
        wantsLayer = true
        layer = metalLayer

        let pipeline = BipMetalGlowPipeline.shared
        metalLayer.device = pipeline.device
        metalLayer.pixelFormat = .bgra8Unorm
        metalLayer.isOpaque = false
        metalLayer.framebufferOnly = true
        metalLayer.backgroundColor = CGColor.clear
        metalLayer.isHidden = true
    }

    @available(*, unavailable)
    required init?(coder: NSCoder) {
        fatalError("init(coder:) has not been implemented")
    }

    /// Strictly click-through: never intercepts mouse events.
    override func hitTest(_ point: NSPoint) -> NSView? { nil }

    override func viewDidMoveToWindow() {
        super.viewDidMoveToWindow()
        syncDrawableSize()
        evaluateLoopNecessity()
    }

    override func setFrameSize(_ newSize: NSSize) {
        super.setFrameSize(newSize)
        syncDrawableSize()
    }

    func updateInputs(_ next: Inputs) {
        let changed = inputs != next
        let bodyChanged = inputs?.notchLocalRect != next.notchLocalRect
            || inputs?.notchSilhouette != next.notchSilhouette
        inputs = next
        if changed {
            syncDrawableSize()
            if bodyChanged { rebuildBodyCoverage() }
            evaluateLoopNecessity()
        }
    }

    private func syncDrawableSize() {
        let scale = min(window?.backingScaleFactor ?? NSScreen.main?.backingScaleFactor ?? 2.0, 2.0)
        if metalLayer.contentsScale != scale {
            metalLayer.contentsScale = scale
            rebuildBodyCoverage()
        }
        let targetDrawable = CGSize(
            width: max(1, (bounds.width * scale).rounded()),
            height: max(1, (bounds.height * scale).rounded())
        )
        if metalLayer.drawableSize != targetDrawable {
            metalLayer.drawableSize = targetDrawable
        }
    }

    private func evaluateLoopNecessity() {
        guard let inputs, window != nil, BipMetalGlowPipeline.shared.pipelineState != nil else {
            stopDisplayLink()
            metalLayer.isHidden = true
            return
        }

        let targetPhase = BipEdgeGlowPhase.resolve(
            isEnabled: inputs.isEnabled,
            hasExpandedThisTurn: kinematics.hasExpandedThisTurn,
            isVoiceListening: inputs.isVoiceListening,
            isLassoVisible: inputs.isLassoVisible,
            isThinking: inputs.isThinking,
            hasAnswerOrPanel: inputs.hasAnswerOrPanel,
            isSafetyFreeze: inputs.isSafetyFreeze
        )

        let wantsActiveRender = targetPhase == .listening
            || targetPhase == .thinking
            || targetPhase == .collapsing
            || kinematics.isRendering

        if wantsActiveRender {
            if metalLayer.isHidden {
                metalLayer.isHidden = false
            }
            startDisplayLinkIfNeeded()
        } else {
            stopDisplayLink()
            metalLayer.isHidden = true
        }
    }

    private func startDisplayLinkIfNeeded() {
        guard displayLink == nil, let screen = window?.screen ?? NSScreen.main ?? NSScreen.screens.first else {
            return
        }
        let tick = NotchDisplayTick { [weak self] link in
            MainActor.assumeIsolated { self?.stepAndRender(link) }
        }
        let link = screen.displayLink(target: tick, selector: #selector(NotchDisplayTick.tick(_:)))
        link.add(to: .main, forMode: .common)
        displayLink = link
        displayTick = tick
        lastTimestamp = nil
    }

    private func stopDisplayLink() {
        displayLink?.invalidate()
        displayLink = nil
        displayTick = nil
        lastTimestamp = nil
    }

    private func stepAndRender(_ link: CADisplayLink) {
        guard let inputs else {
            stopDisplayLink()
            metalLayer.isHidden = true
            return
        }

        let prev = lastTimestamp ?? (link.timestamp - link.duration)
        let dt = min(max(link.timestamp - prev, 1.0 / 240.0), 1.0 / 20.0)
        lastTimestamp = link.timestamp

        let liveMic = max(Double(voiceLevel.current), BibAudioLevelMeter.shared.level())
        let resolvedPhase = kinematics.step(
            dt: dt,
            isEnabled: inputs.isEnabled,
            isVoiceListening: inputs.isVoiceListening,
            isLassoVisible: inputs.isLassoVisible,
            isThinking: inputs.isThinking,
            hasAnswerOrPanel: inputs.hasAnswerOrPanel,
            isSafetyFreeze: inputs.isSafetyFreeze,
            micLevel: liveMic,
            reduceMotion: inputs.reduceMotion
        )

        guard kinematics.isRendering else {
            renderClearFrame()
            metalLayer.isHidden = true
            stopDisplayLink()
            return
        }

        let prefersPanel = resolvedPhase == .collapsing || inputs.hasAnswerOrPanel
        let geometry = BipGlowGeometry.resolve(
            screenSize: inputs.screenSize,
            notchLocalRect: inputs.notchLocalRect,
            panelLocalRect: inputs.panelLocalRect,
            edge: inputs.edge,
            prefersPanelTarget: prefersPanel,
            isFloatingFreely: inputs.isFloatingFreely
        )
        let (ring, radius) = geometry.interpolatedRect(
            screenSize: inputs.screenSize,
            expansion: kinematics.expansion
        )
        let rgb = inputs.theme.glowRGB
        var uniforms = BipMetalGlowUniforms(
            geom0: SIMD4<Float>(
                Float(inputs.screenSize.width),
                Float(inputs.screenSize.height),
                Float(radius),
                Float(kinematics.expansion)
            ),
            ringRect: SIMD4<Float>(
                Float(ring.minX),
                Float(ring.minY),
                Float(ring.width),
                Float(ring.height)
            ),
            anchorAndMotion: SIMD4<Float>(
                Float(geometry.normalizedAnchor.x),
                Float(geometry.normalizedAnchor.y),
                Float(kinematics.visibility),
                Float(kinematics.flowTime)
            ),
            style: SIMD4<Float>(
                Float(kinematics.smoothedVoiceLevel),
                Float(kinematics.shaderStyleMix),
                resolvedPhase == .collapsing ? 1.0 : 0.0,
                inputs.reduceMotion ? 1.0 : 0.0
            ),
            themeAccent: SIMD4<Float>(Float(rgb.red), Float(rgb.green), Float(rgb.blue), 1.0),
            bodyMask: SIMD4<Float>(
                Float(inputs.notchLocalRect?.minX ?? 0),
                Float(inputs.notchLocalRect?.minY ?? 0),
                Float(inputs.notchLocalRect?.width ?? 0),
                Float(inputs.notchLocalRect?.height ?? 0)
            ),
            bodyMaskStyle: SIMD4<Float>(0, bodyCoverage == nil ? 0 : 1, 0, 0)
        )

        encodeFrame(uniforms: &uniforms)
    }

    /// Rasterizes BIP's outline into a single-channel coverage texture the size of its rect,
    /// at drawable scale. Rebuilt only when the body's rect or shape changes, never per frame.
    private func rebuildBodyCoverage() {
        guard let inputs, let rect = inputs.notchLocalRect, let silhouette = inputs.notchSilhouette,
              let device = BipMetalGlowPipeline.shared.device,
              rect.width >= 1, rect.height >= 1
        else {
            bodyCoverage = nil
            return
        }
        let scale = metalLayer.contentsScale
        let width = Int((rect.width * scale).rounded(.up))
        let height = Int((rect.height * scale).rounded(.up))
        guard let context = CGContext(
            data: nil,
            width: width,
            height: height,
            bitsPerComponent: 8,
            bytesPerRow: width,
            space: CGColorSpaceCreateDeviceGray(),
            bitmapInfo: CGImageAlphaInfo.none.rawValue
        ) else {
            bodyCoverage = nil
            return
        }
        // Row 0 of the bitmap is the body's top edge, matching the shader's top-left points.
        context.translateBy(x: 0, y: CGFloat(height))
        context.scaleBy(x: scale, y: -scale)
        context.setFillColor(gray: 1, alpha: 1)
        context.addPath(silhouette.shape.path(in: CGRect(origin: .zero, size: rect.size)).cgPath)
        context.fillPath()

        let descriptor = MTLTextureDescriptor.texture2DDescriptor(
            pixelFormat: .r8Unorm,
            width: width,
            height: height,
            mipmapped: false
        )
        descriptor.usage = .shaderRead
        guard let texture = device.makeTexture(descriptor: descriptor), let bytes = context.data else {
            bodyCoverage = nil
            return
        }
        texture.replace(
            region: MTLRegionMake2D(0, 0, width, height),
            mipmapLevel: 0,
            withBytes: bytes,
            bytesPerRow: context.bytesPerRow
        )
        bodyCoverage = texture
    }

    private func encodeFrame(uniforms: inout BipMetalGlowUniforms) {
        let pipeline = BipMetalGlowPipeline.shared
        guard let queue = pipeline.commandQueue,
              let pso = pipeline.pipelineState,
              let drawable = metalLayer.nextDrawable(),
              let cmd = queue.makeCommandBuffer()
        else { return }

        let pass = MTLRenderPassDescriptor()
        pass.colorAttachments[0].texture = drawable.texture
        pass.colorAttachments[0].loadAction = .clear
        pass.colorAttachments[0].clearColor = MTLClearColor(red: 0, green: 0, blue: 0, alpha: 0)
        pass.colorAttachments[0].storeAction = .store

        if let enc = cmd.makeRenderCommandEncoder(descriptor: pass) {
            enc.setRenderPipelineState(pso)
            enc.setFragmentBytes(&uniforms, length: MemoryLayout<BipMetalGlowUniforms>.stride, index: 0)
            enc.setFragmentTexture(bodyCoverage ?? BipMetalGlowPipeline.shared.emptyCoverage, index: 0)
            enc.drawPrimitives(type: .triangleStrip, vertexStart: 0, vertexCount: 4)
            enc.endEncoding()
        }
        cmd.present(drawable)
        cmd.commit()
    }

    private func renderClearFrame() {
        guard let queue = BipMetalGlowPipeline.shared.commandQueue,
              let drawable = metalLayer.nextDrawable(),
              let cmd = queue.makeCommandBuffer()
        else { return }
        let pass = MTLRenderPassDescriptor()
        pass.colorAttachments[0].texture = drawable.texture
        pass.colorAttachments[0].loadAction = .clear
        pass.colorAttachments[0].clearColor = MTLClearColor(red: 0, green: 0, blue: 0, alpha: 0)
        pass.colorAttachments[0].storeAction = .store
        if let enc = cmd.makeRenderCommandEncoder(descriptor: pass) {
            enc.endEncoding()
        }
        cmd.present(drawable)
        cmd.commit()
    }
}
