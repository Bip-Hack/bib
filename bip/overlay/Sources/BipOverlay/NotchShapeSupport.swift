// Minimal local copies of the team repo's PlovCore types that NotchShape needs
// (Bip-Hack/bib, app/Sources/PlovCore/NotchGeometry.swift: NotchEdge, NotchLayout radii).
import CoreGraphics

enum NotchEdge: String, Sendable, Equatable, CaseIterable {
    case top, right, bottom, left
    var isVertical: Bool { self == .right || self == .left }
}

enum NotchLayout {
    static let curlRadius: CGFloat = 14
    static let cornerRadius: CGFloat = 12
}
