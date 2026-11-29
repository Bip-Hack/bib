import SwiftUI

enum BipTheme {
    /// Electric cyan (#22D3EE) — local offline mode
    static let cyan = Color(red: 34.0 / 255.0, green: 211.0 / 255.0, blue: 238.0 / 255.0)
    /// Deep cyan accent (#06B6D4)
    static let cyanDeep = Color(red: 6.0 / 255.0, green: 182.0 / 255.0, blue: 212.0 / 255.0)
    /// Emerald (#10B981) — 0 B cloud offline badge
    static let emerald = Color(red: 16.0 / 255.0, green: 185.0 / 255.0, blue: 129.0 / 255.0)
    /// Crimson (#EF4444) — lock shield & security guard
    static let crimson = Color(red: 239.0 / 255.0, green: 68.0 / 255.0, blue: 68.0 / 255.0)
    /// Soft crimson highlight (#F87171)
    static let crimsonBright = Color(red: 248.0 / 255.0, green: 113.0 / 255.0, blue: 113.0 / 255.0)
    /// Gemini escalation purple (#A855F7)
    static let geminiPurple = Color(red: 168.0 / 255.0, green: 85.0 / 255.0, blue: 247.0 / 255.0)
    /// Gemini escalation gold (#F59E0B)
    static let geminiGold = Color(red: 245.0 / 255.0, green: 158.0 / 255.0, blue: 11.0 / 255.0)

    /// High-contrast dark-glass pill background
    static let glassFill = Color(red: 10.0 / 255.0, green: 14.0 / 255.0, blue: 23.0 / 255.0).opacity(0.90)
    static let glassSubtleBorder = Color.white.opacity(0.14)
    static let textPrimary = Color.white.opacity(0.96)
    static let textSecondary = Color.white.opacity(0.72)

    static let geminiGradient = LinearGradient(
        colors: [geminiPurple, geminiGold],
        startPoint: .topLeading,
        endPoint: .bottomTrailing
    )

    static let cyanGradient = LinearGradient(
        colors: [cyan, cyanDeep],
        startPoint: .topLeading,
        endPoint: .bottomTrailing
    )
}
