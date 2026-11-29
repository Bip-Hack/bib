import CoreGraphics
import Foundation

/// Drawable vector primitive emitted by the local engine for Teach Mode & screen annotations.
public enum AnnotationKind: String, Sendable, Equatable, Codable, CaseIterable {
    case arrow
    case ring
    case spotlight
    case stepBadge = "step_badge"

    public init(rawWireValue: String) {
        switch rawWireValue.trimmingCharacters(in: .whitespacesAndNewlines).lowercased() {
        case "arrow", "pointer_arrow", "bezier_arrow":
            self = .arrow
        case "ring", "circle", "halo":
            self = .ring
        case "spotlight", "highlight", "frame", "box":
            self = .spotlight
        case "step_badge", "stepbadge", "badge", "pill":
            self = .stepBadge
        default:
            self = .spotlight
        }
    }

    public init(from decoder: Decoder) throws {
        let container = try decoder.singleValueContainer()
        let raw = try container.decode(String.self)
        self = AnnotationKind(rawWireValue: raw)
    }

    public func encode(to encoder: Encoder) throws {
        var container = encoder.singleValueContainer()
        try container.encode(rawValue)
    }
}

/// Progression state of a step or annotation in a multi-step visual walkthrough.
public enum AnnotationStepStatus: String, Sendable, Equatable, Codable, CaseIterable {
    case upcoming
    case active
    case completed

    public init(from decoder: Decoder) throws {
        let container = try decoder.singleValueContainer()
        let raw = try container.decode(String.self).trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        switch raw {
        case "completed", "done", "checked":
            self = .completed
        case "upcoming", "pending", "next":
            self = .upcoming
        default:
            self = .active
        }
    }
}

/// Semantic accent palette aligned with Plov's BorderBeam tokens.
public enum AnnotationColorToken: String, Sendable, Equatable, Codable, CaseIterable {
    case ocean
    case amber
    case crimson
    case emerald

    public init(from decoder: Decoder) throws {
        let container = try decoder.singleValueContainer()
        let raw = try container.decode(String.self).trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        switch raw {
        case "amber", "sunset", "base":
            self = .amber
        case "crimson", "alert", "red":
            self = .crimson
        case "emerald", "done", "green":
            self = .emerald
        default:
            self = .ocean
        }
    }
}

/// A single step in an offline multi-step visual guide anchored to a real AX element rect.
public struct TeachStep: Sendable, Equatable, Codable, Identifiable {
    public var step: Int
    public var title: String
    public var instruction: String?
    public var action: String?
    public var targetId: Int?
    public var targetLabel: String?
    public var rect: TargetRect
    public var status: AnnotationStepStatus
    public var kind: AnnotationKind

    public var id: Int { step }

    public init(
        step: Int,
        title: String,
        instruction: String? = nil,
        action: String? = nil,
        targetId: Int? = nil,
        targetLabel: String? = nil,
        rect: TargetRect,
        status: AnnotationStepStatus = .upcoming,
        kind: AnnotationKind = .ring
    ) {
        self.step = step
        self.title = title
        self.instruction = instruction
        self.action = action
        self.targetId = targetId
        self.targetLabel = targetLabel
        self.rect = rect
        self.status = status
        self.kind = kind
    }

    private enum CodingKeys: String, CodingKey {
        case step
        case title
        case instruction
        case action
        case targetId = "target_id"
        case targetLabel = "target_label"
        case rect
        case status
        case kind
    }

    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        self.step = try container.decode(Int.self, forKey: .step)
        self.title = try container.decode(String.self, forKey: .title)
        self.instruction = try container.decodeIfPresent(String.self, forKey: .instruction)
        self.action = try container.decodeIfPresent(String.self, forKey: .action)
        self.targetId = try container.decodeIfPresent(Int.self, forKey: .targetId)
        self.targetLabel = try container.decodeIfPresent(String.self, forKey: .targetLabel)
        self.rect = try container.decode(TargetRect.self, forKey: .rect)
        self.status = try container.decodeIfPresent(AnnotationStepStatus.self, forKey: .status) ?? .upcoming
        self.kind = try container.decodeIfPresent(AnnotationKind.self, forKey: .kind) ?? .ring
    }
}

/// Drawable overlay primitive anchored to real macOS AX element rects.
public struct OverlayAnnotation: Sendable, Equatable, Codable, Identifiable {
    public var id: String
    public var kind: AnnotationKind
    public var step: Int?
    public var rect: TargetRect
    public var fromRect: TargetRect?
    public var label: String?
    public var status: AnnotationStepStatus
    public var color: AnnotationColorToken
    /// 0-based narration beat index controlling progressive voice-synced reveal.
    public var beatIndex: Int?
    /// Intra-beat choreography stagger in milliseconds (arrow 0 -> spotlight 140 -> ring 220 -> badge 320).
    public var revealDelayMs: Int?

    public init(
        id: String,
        kind: AnnotationKind,
        step: Int? = nil,
        rect: TargetRect,
        fromRect: TargetRect? = nil,
        label: String? = nil,
        status: AnnotationStepStatus = .active,
        color: AnnotationColorToken = .ocean,
        beatIndex: Int? = nil,
        revealDelayMs: Int? = nil
    ) {
        self.id = id
        self.kind = kind
        self.step = step
        self.rect = rect
        self.fromRect = fromRect
        self.label = label
        self.status = status
        self.color = color
        self.beatIndex = beatIndex
        self.revealDelayMs = revealDelayMs
    }

    /// Resolved 0-based narration beat index for progressive voice-synced reveals.
    public var resolvedBeatIndex: Int {
        if let beatIndex {
            return max(0, beatIndex)
        }
        if let step {
            return max(0, step - 1)
        }
        return 0
    }

    /// Resolved intra-beat choreography delay (ms): arrows lead (0ms), spotlights/rings overlap, badges land last.
    public var resolvedRevealDelayMs: Int {
        if let revealDelayMs {
            return max(0, revealDelayMs)
        }
        return Self.defaultRevealDelayMs(for: kind)
    }

    /// Drawing order inside one beat. The arrow head rides the drawing tip, the spotlight fades
    /// in as it nears the target, the ring is drawn once it lands, the badge arrives last.
    /// Mirrors `REVEAL_DELAY_MS` in `engine/teach.py`.
    public static func defaultRevealDelayMs(for kind: AnnotationKind) -> Int {
        switch kind {
        case .arrow: return 0
        case .spotlight: return 140
        case .ring: return 220
        case .stepBadge: return 320
        }
    }

    private enum CodingKeys: String, CodingKey {
        case id
        case kind = "type"
        case altKind = "kind"
        case step
        case rect
        case fromRect = "from_rect"
        case label
        case status
        case color
        case beatIndex = "beat_index"
        case revealDelayMs = "reveal_delay_ms"
    }

    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        let decodedKind: AnnotationKind
        if let primary = try container.decodeIfPresent(AnnotationKind.self, forKey: .kind) {
            decodedKind = primary
        } else if let secondary = try container.decodeIfPresent(AnnotationKind.self, forKey: .altKind) {
            decodedKind = secondary
        } else {
            decodedKind = .spotlight
        }
        self.kind = decodedKind
        self.step = try container.decodeIfPresent(Int.self, forKey: .step)
        self.rect = try container.decode(TargetRect.self, forKey: .rect)
        self.fromRect = try container.decodeIfPresent(TargetRect.self, forKey: .fromRect)
        self.label = try container.decodeIfPresent(String.self, forKey: .label)
        self.status = try container.decodeIfPresent(AnnotationStepStatus.self, forKey: .status) ?? .active
        self.color = try container.decodeIfPresent(AnnotationColorToken.self, forKey: .color) ?? .ocean
        self.beatIndex = try container.decodeIfPresent(Int.self, forKey: .beatIndex)
        self.revealDelayMs = try container.decodeIfPresent(Int.self, forKey: .revealDelayMs)
        if let decodedId = try container.decodeIfPresent(String.self, forKey: .id), !decodedId.isEmpty {
            self.id = decodedId
        } else {
            let stepPart = self.step.map { "step-\($0)-" } ?? ""
            self.id = "\(stepPart)\(decodedKind.rawValue)"
        }
    }

    public func encode(to encoder: Encoder) throws {
        var container = encoder.container(keyedBy: CodingKeys.self)
        try container.encode(id, forKey: .id)
        try container.encode(kind, forKey: .kind)
        try container.encodeIfPresent(step, forKey: .step)
        try container.encode(rect, forKey: .rect)
        try container.encodeIfPresent(fromRect, forKey: .fromRect)
        try container.encodeIfPresent(label, forKey: .label)
        try container.encode(status, forKey: .status)
        try container.encode(color, forKey: .color)
        try container.encodeIfPresent(beatIndex, forKey: .beatIndex)
        try container.encodeIfPresent(revealDelayMs, forKey: .revealDelayMs)
    }
}

/// Deterministically builds the layered drawing primitives for a multi-step guide.
public enum TeachAnnotationBuilder {
    public static func buildAnnotations(
        for steps: [TeachStep],
        activeStepIndex: Int
    ) -> [OverlayAnnotation] {
        guard !steps.isEmpty else { return [] }
        var result: [OverlayAnnotation] = []
        result.reserveCapacity(steps.count * 4)

        for (index, step) in steps.enumerated() {
            let status: AnnotationStepStatus =
                if index < activeStepIndex {
                    .completed
                } else if index == activeStepIndex {
                    .active
                } else {
                    .upcoming
                }
            let color: AnnotationColorToken = status == .completed ? .emerald : .ocean
            let previousRect: TargetRect? = index > 0 ? steps[index - 1].rect : nil

            result.append(
                OverlayAnnotation(
                    id: "step-\(step.step)-spotlight",
                    kind: .spotlight,
                    step: step.step,
                    rect: step.rect,
                    label: step.title,
                    status: status,
                    color: color,
                    beatIndex: index,
                    revealDelayMs: OverlayAnnotation.defaultRevealDelayMs(for: .spotlight)
                )
            )

            if status == .active || status == .completed || step.kind == .ring {
                result.append(
                    OverlayAnnotation(
                        id: "step-\(step.step)-ring",
                        kind: .ring,
                        step: step.step,
                        rect: step.rect,
                        label: step.title,
                        status: status,
                        color: color,
                        beatIndex: index,
                        revealDelayMs: OverlayAnnotation.defaultRevealDelayMs(for: .ring)
                    )
                )
            }

            result.append(
                OverlayAnnotation(
                    id: "step-\(step.step)-arrow",
                    kind: .arrow,
                    step: step.step,
                    rect: step.rect,
                    fromRect: previousRect,
                    status: status,
                    color: color,
                    beatIndex: index,
                    revealDelayMs: OverlayAnnotation.defaultRevealDelayMs(for: .arrow)
                )
            )

            result.append(
                OverlayAnnotation(
                    id: "step-\(step.step)-badge",
                    kind: .stepBadge,
                    step: step.step,
                    rect: step.rect,
                    label: "\(step.step). \(step.title)",
                    status: status,
                    color: color,
                    beatIndex: index,
                    revealDelayMs: OverlayAnnotation.defaultRevealDelayMs(for: .stepBadge)
                )
            )
        }

        return result
    }
}

/// Pure value-type state machine managing multi-step teach progression and click-through hit matching.
public struct TeachSessionState: Sendable, Equatable {
    public var sessionId: String
    public var goal: String
    public var steps: [TeachStep]
    public var activeStepIndex: Int
    public var annotations: [OverlayAnnotation]
    /// Number of narration beats currently revealed on screen (1-based count; `steps.count` = all revealed).
    public var revealedBeatCount: Int
    /// Currently spoken narration beat index (0-based), used to swoop Bib & highlight active sentence.
    public var currentNarrationBeat: Int
    /// Exact sentence currently being spoken by Phonon/Gradium for the active beat.
    public var narrationSentence: String?
    /// True when the walkthrough is revealing beat by beat synced to voice narration.
    public var isProgressiveReveal: Bool

    public init(
        sessionId: String,
        goal: String,
        steps: [TeachStep],
        activeStepIndex: Int = 0,
        annotations: [OverlayAnnotation]? = nil,
        revealedBeatCount: Int? = nil,
        currentNarrationBeat: Int? = nil,
        narrationSentence: String? = nil,
        isProgressiveReveal: Bool = false
    ) {
        self.sessionId = sessionId
        self.goal = goal
        self.steps = steps
        self.activeStepIndex = max(0, min(activeStepIndex, steps.count))
        let defaultRevealed = isProgressiveReveal ? min(max(1, self.activeStepIndex + 1), max(1, steps.count)) : steps.count
        self.revealedBeatCount = min(max(1, revealedBeatCount ?? defaultRevealed), max(1, steps.count))
        self.currentNarrationBeat = max(0, min(currentNarrationBeat ?? self.activeStepIndex, max(0, steps.count - 1)))
        self.narrationSentence = narrationSentence
        self.isProgressiveReveal = isProgressiveReveal
        self.annotations = []
        syncStepStatuses()
        if let annotations, !annotations.isEmpty {
            self.annotations = annotations
        } else {
            self.annotations = TeachAnnotationBuilder.buildAnnotations(
                for: self.steps,
                activeStepIndex: self.activeStepIndex
            )
        }
    }

    /// Annotations visible right now under progressive voice-synced reveal.
    public var visibleAnnotations: [OverlayAnnotation] {
        guard isProgressiveReveal else { return annotations }
        let limit = max(revealedBeatCount, activeStepIndex + 1)
        return annotations.filter { $0.resolvedBeatIndex < limit }
    }

    /// The step currently being highlighted by voice narration (falls back to activeStep).
    public var narratedStep: TeachStep? {
        if steps.indices.contains(currentNarrationBeat) {
            return steps[currentNarrationBeat]
        }
        return currentStep
    }

    /// Reveals up through `beatIndex` (0-based) as a new spoken sentence starts playing.
    @discardableResult
    public mutating func revealBeat(_ beatIndex: Int, sentence: String? = nil) -> Bool {
        guard !steps.isEmpty else { return false }
        let clampedBeat = max(0, min(beatIndex, steps.count - 1))
        let nextCount = max(revealedBeatCount, clampedBeat + 1)
        let changed = nextCount != revealedBeatCount
            || currentNarrationBeat != clampedBeat
            || (sentence != nil && sentence != narrationSentence)
        revealedBeatCount = nextCount
        currentNarrationBeat = clampedBeat
        if let sentence, !sentence.isEmpty {
            narrationSentence = sentence
        }
        return changed
    }

    public var isCompleted: Bool {
        !steps.isEmpty && activeStepIndex >= steps.count
    }

    public var currentStep: TeachStep? {
        guard steps.indices.contains(activeStepIndex) else { return nil }
        return steps[activeStepIndex]
    }

    public var completedCount: Int {
        min(activeStepIndex, steps.count)
    }

    public var totalCount: Int {
        steps.count
    }

    public var progressFraction: Double {
        guard !steps.isEmpty else { return 0 }
        return Double(completedCount) / Double(steps.count)
    }

    /// Advances to the next step and rebuilds annotations. Returns `true` if state changed.
    @discardableResult
    public mutating func advance() -> Bool {
        guard activeStepIndex < steps.count else { return false }
        activeStepIndex += 1
        revealedBeatCount = min(max(revealedBeatCount, activeStepIndex + 1), max(1, steps.count))
        if steps.indices.contains(activeStepIndex) {
            currentNarrationBeat = activeStepIndex
        }
        rebuildAnnotations()
        return true
    }

    /// Steps back to the previous step. Returns `true` if state changed.
    @discardableResult
    public mutating func previous() -> Bool {
        guard activeStepIndex > 0 else { return false }
        activeStepIndex -= 1
        currentNarrationBeat = activeStepIndex
        rebuildAnnotations()
        return true
    }

    /// Jumps directly to a specific 0-based step index (clamped to `0...steps.count`).
    public mutating func jump(to index: Int) {
        activeStepIndex = max(0, min(index, steps.count))
        revealedBeatCount = min(max(revealedBeatCount, activeStepIndex + 1), max(1, steps.count))
        if steps.indices.contains(activeStepIndex) {
            currentNarrationBeat = activeStepIndex
        }
        rebuildAnnotations()
    }

    /// Checks whether a passive click-through mouse-down in CG global coordinates hit the
    /// currently active step's AX element rect (with generous hit slop), advancing if hit.
    @discardableResult
    public mutating func handleClick(atCGPoint point: CGPoint, slop: CGFloat = 10) -> Bool {
        guard let active = currentStep else { return false }
        let hitRect = active.rect.cgRect.insetBy(dx: -slop, dy: -slop)
        guard hitRect.contains(point) else { return false }
        return advance()
    }

    private mutating func syncStepStatuses() {
        for index in steps.indices {
            if index < activeStepIndex {
                steps[index].status = .completed
            } else if index == activeStepIndex {
                steps[index].status = .active
            } else {
                steps[index].status = .upcoming
            }
        }
    }

    private mutating func rebuildAnnotations() {
        syncStepStatuses()
        annotations = TeachAnnotationBuilder.buildAnnotations(
            for: steps,
            activeStepIndex: activeStepIndex
        )
    }
}
