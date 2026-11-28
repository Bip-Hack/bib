import Foundation

/// Wait decision returned by `PasteTransactionState.evaluate(atMs:)`
/// (ported from Handy's `paste_tx/mod.rs`, MIT License, Copyright (c) 2025 CJ Pais).
public enum PasteWaitDecision: Sendable, Equatable {
    case keepWaiting
    case finish
}

/// Pure, testable state machine for receipt-sequenced macOS clipboard paste.
///
/// Tracks when the transcript promise was published, when Cmd+V was injected, and every
/// `pasteboard:provideDataForType:` callback ("read receipt"). Only receipts arriving
/// *after* chord injection prove the focused app read the clipboard; earlier reads come
/// from eager clipboard managers and are ignored.
public struct PasteTransactionState: Sendable, Equatable {
    /// Quiet window after the last post-injection read (handles apps like Chromium/Slack
    /// that probe and then read the pasteboard multiple times per paste).
    public static let defaultQuietPeriodMs: Int64 = 200
    /// Upper bound before restoring the previous clipboard even if no receipt arrived.
    public static let defaultRestoreTimeoutMs: Int64 = 8_000
    /// Short timeout when synthesizing Cmd+V failed outright.
    public static let defaultFailedInjectionTimeoutMs: Int64 = 500

    public let publishedAtMs: Int64
    public let quietPeriodMs: Int64
    public let restoreTimeoutMs: Int64
    public let failedInjectionTimeoutMs: Int64

    public var injectedAtMs: Int64?
    public var injectionFailed: Bool = false
    public var receiptsMs: [Int64] = []
    public var ownershipLost: Bool = false
    public var cancelled: Bool = false

    public init(
        publishedAtMs: Int64,
        quietPeriodMs: Int64 = PasteTransactionState.defaultQuietPeriodMs,
        restoreTimeoutMs: Int64 = PasteTransactionState.defaultRestoreTimeoutMs,
        failedInjectionTimeoutMs: Int64 = PasteTransactionState.defaultFailedInjectionTimeoutMs
    ) {
        self.publishedAtMs = publishedAtMs
        self.quietPeriodMs = max(20, quietPeriodMs)
        self.restoreTimeoutMs = max(200, restoreTimeoutMs)
        self.failedInjectionTimeoutMs = max(50, failedInjectionTimeoutMs)
    }

    public mutating func recordReceipt(atMs: Int64) {
        receiptsMs.append(atMs)
    }

    public var lastReceiptAfterInjectionMs: Int64? {
        guard let injectedAtMs else { return nil }
        return receiptsMs.last(where: { $0 >= injectedAtMs })
    }

    public var anyReceiptAfterInjection: Bool {
        lastReceiptAfterInjectionMs != nil
    }

    public func evaluate(atMs nowMs: Int64) -> PasteWaitDecision {
        if ownershipLost || cancelled {
            return .finish
        }
        if let lastReceipt = lastReceiptAfterInjectionMs {
            if (nowMs - lastReceipt) >= quietPeriodMs {
                return .finish
            }
        }
        let deadline = injectionFailed ? failedInjectionTimeoutMs : restoreTimeoutMs
        if (nowMs - publishedAtMs) >= deadline {
            return .finish
        }
        return .keepWaiting
    }

    /// Guard check before restoring the user's previous clipboard: if the user copied
    /// something else in the meantime (`changeCount` changed or ownership lost), leave
    /// their newer clipboard untouched.
    public static func shouldRestorePreviousClipboard(
        ownershipLost: Bool,
        currentChangeCount: Int,
        expectedChangeCount: Int
    ) -> Bool {
        !ownershipLost && currentChangeCount == expectedChangeCount
    }
}
