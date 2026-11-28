import Foundation

/// Single model's prediction inside a Base vs Bib comparison round.
public struct CompareSideResult: Sendable, Equatable, Codable {
    public var side: String
    public var label: String
    public var model: String
    public var action: String
    public var targetId: Int?
    public var targetLabel: String
    public var targetRect: TargetRect?
    public var latencyMs: Int
    public var correct: Bool
    public var verdictSource: String?
    public var reason: String?
    public var risk: String?

    public init(
        side: String,
        label: String,
        model: String,
        action: String,
        targetId: Int? = nil,
        targetLabel: String = "",
        targetRect: TargetRect? = nil,
        latencyMs: Int = 0,
        correct: Bool = false,
        verdictSource: String? = nil,
        reason: String? = nil,
        risk: String? = nil
    ) {
        self.side = side
        self.label = label
        self.model = model
        self.action = action
        self.targetId = targetId
        self.targetLabel = targetLabel
        self.targetRect = targetRect
        self.latencyMs = latencyMs
        self.correct = correct
        self.verdictSource = verdictSource
        self.reason = reason
        self.risk = risk
    }

    private enum CodingKeys: String, CodingKey {
        case side
        case label
        case model
        case action
        case targetId = "target_id"
        case targetLabel = "target_label"
        case targetRect = "target_rect"
        case latencyMs = "latency_ms"
        case correct
        case verdictSource = "verdict_source"
        case reason
        case risk
    }

    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        self.side = try container.decodeIfPresent(String.self, forKey: .side) ?? "base"
        self.label = try container.decodeIfPresent(String.self, forKey: .label) ?? (self.side == "bib" ? "Bib (Distil)" : "Base Qwen3.5-2B")
        self.model = try container.decodeIfPresent(String.self, forKey: .model) ?? ""
        self.action = try container.decodeIfPresent(String.self, forKey: .action) ?? "point"
        self.targetId = try container.decodeIfPresent(Int.self, forKey: .targetId)
        self.targetLabel = try container.decodeIfPresent(String.self, forKey: .targetLabel) ?? ""
        if let rect = try container.decodeIfPresent(TargetRect.self, forKey: .targetRect), rect.isNonEmpty {
            self.targetRect = rect
        } else {
            self.targetRect = nil
        }
        if let intMs = try? container.decodeIfPresent(Int.self, forKey: .latencyMs) {
            self.latencyMs = intMs
        } else if let dblMs = try? container.decodeIfPresent(Double.self, forKey: .latencyMs) {
            self.latencyMs = Int(dblMs.rounded())
        } else {
            self.latencyMs = 0
        }
        self.correct = try container.decodeIfPresent(Bool.self, forKey: .correct) ?? false
        self.verdictSource = try container.decodeIfPresent(String.self, forKey: .verdictSource)
        self.reason = try container.decodeIfPresent(String.self, forKey: .reason)
        self.risk = try container.decodeIfPresent(String.self, forKey: .risk)
    }
}

/// Running scoreboard across Base vs Bib comparison rounds.
public struct CompareScoreboard: Sendable, Equatable, Codable {
    public var rounds: Int
    public var baseCorrect: Int
    public var baseIncorrect: Int
    public var bibCorrect: Int
    public var bibIncorrect: Int
    public var baseAccuracyPct: Double
    public var bibAccuracyPct: Double
    public var baseAvgMs: Int
    public var bibAvgMs: Int
    public var bibWins: Int
    public var baseWins: Int
    public var ties: Int

    public static let empty = CompareScoreboard(
        rounds: 0,
        baseCorrect: 0,
        baseIncorrect: 0,
        bibCorrect: 0,
        bibIncorrect: 0,
        baseAccuracyPct: 0,
        bibAccuracyPct: 0,
        baseAvgMs: 0,
        bibAvgMs: 0,
        bibWins: 0,
        baseWins: 0,
        ties: 0
    )

    public init(
        rounds: Int = 0,
        baseCorrect: Int = 0,
        baseIncorrect: Int = 0,
        bibCorrect: Int = 0,
        bibIncorrect: Int = 0,
        baseAccuracyPct: Double = 0,
        bibAccuracyPct: Double = 0,
        baseAvgMs: Int = 0,
        bibAvgMs: Int = 0,
        bibWins: Int = 0,
        baseWins: Int = 0,
        ties: Int = 0
    ) {
        self.rounds = rounds
        self.baseCorrect = baseCorrect
        self.baseIncorrect = baseIncorrect
        self.bibCorrect = bibCorrect
        self.bibIncorrect = bibIncorrect
        self.baseAccuracyPct = baseAccuracyPct
        self.bibAccuracyPct = bibAccuracyPct
        self.baseAvgMs = baseAvgMs
        self.bibAvgMs = bibAvgMs
        self.bibWins = bibWins
        self.baseWins = baseWins
        self.ties = ties
    }

    private enum CodingKeys: String, CodingKey {
        case rounds
        case baseCorrect = "base_correct"
        case baseIncorrect = "base_incorrect"
        case bibCorrect = "bib_correct"
        case bibIncorrect = "bib_incorrect"
        case baseAccuracyPct = "base_accuracy_pct"
        case bibAccuracyPct = "bib_accuracy_pct"
        case baseAvgMs = "base_avg_ms"
        case bibAvgMs = "bib_avg_ms"
        case bibWins = "bib_wins"
        case baseWins = "base_wins"
        case ties
    }

    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        self.rounds = try c.decodeIfPresent(Int.self, forKey: .rounds) ?? 0
        self.baseCorrect = try c.decodeIfPresent(Int.self, forKey: .baseCorrect) ?? 0
        self.baseIncorrect = try c.decodeIfPresent(Int.self, forKey: .baseIncorrect) ?? 0
        self.bibCorrect = try c.decodeIfPresent(Int.self, forKey: .bibCorrect) ?? 0
        self.bibIncorrect = try c.decodeIfPresent(Int.self, forKey: .bibIncorrect) ?? 0
        self.baseAccuracyPct = try c.decodeIfPresent(Double.self, forKey: .baseAccuracyPct) ?? 0
        self.bibAccuracyPct = try c.decodeIfPresent(Double.self, forKey: .bibAccuracyPct) ?? 0
        self.baseAvgMs = try c.decodeIfPresent(Int.self, forKey: .baseAvgMs) ?? 0
        self.bibAvgMs = try c.decodeIfPresent(Int.self, forKey: .bibAvgMs) ?? 0
        self.bibWins = try c.decodeIfPresent(Int.self, forKey: .bibWins) ?? 0
        self.baseWins = try c.decodeIfPresent(Int.self, forKey: .baseWins) ?? 0
        self.ties = try c.decodeIfPresent(Int.self, forKey: .ties) ?? 0
    }
}

/// Complete side-by-side comparison round emitted by `engine/server.py`.
public struct CompareResult: Sendable, Equatable, Codable {
    public var roundId: String
    public var prompt: String
    public var appName: String?
    public var trainedFallbackToBase: Bool
    public var preview: Bool
    public var base: CompareSideResult
    public var bib: CompareSideResult

    public init(
        roundId: String,
        prompt: String,
        appName: String? = nil,
        trainedFallbackToBase: Bool = false,
        preview: Bool = false,
        base: CompareSideResult,
        bib: CompareSideResult
    ) {
        self.roundId = roundId
        self.prompt = prompt
        self.appName = appName
        self.trainedFallbackToBase = trainedFallbackToBase
        self.preview = preview
        self.base = base
        self.bib = bib
    }

    private enum CodingKeys: String, CodingKey {
        case roundId = "round_id"
        case prompt
        case appName = "app"
        case trainedFallbackToBase = "trained_fallback_to_base"
        case preview
        case base
        case bib
    }

    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        self.roundId = try c.decodeIfPresent(String.self, forKey: .roundId) ?? "cmp"
        self.prompt = try c.decodeIfPresent(String.self, forKey: .prompt) ?? ""
        self.appName = try c.decodeIfPresent(String.self, forKey: .appName)
        self.trainedFallbackToBase = try c.decodeIfPresent(Bool.self, forKey: .trainedFallbackToBase) ?? false
        self.preview = try c.decodeIfPresent(Bool.self, forKey: .preview) ?? false
        self.base = try c.decode(CompareSideResult.self, forKey: .base)
        self.bib = try c.decode(CompareSideResult.self, forKey: .bib)
    }
}
