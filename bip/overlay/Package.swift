// swift-tools-version: 6.0
import PackageDescription

let package = Package(
    name: "BipOverlay",
    platforms: [
        .macOS(.v15),
    ],
    products: [
        .library(
            name: "BipOverlayCore",
            targets: ["BipOverlayCore"]
        ),
        .executable(
            name: "BipOverlay",
            targets: ["BipOverlay"]
        ),
    ],
    targets: [
        .target(
            name: "BipOverlayCore",
            path: "Sources/BipOverlayCore",
            linkerSettings: [
                .linkedFramework("CoreGraphics"),
                .linkedFramework("Foundation"),
            ]
        ),
        .executableTarget(
            name: "BipOverlay",
            dependencies: ["BipOverlayCore"],
            path: "Sources/BipOverlay",
            linkerSettings: [
                .linkedFramework("AppKit"),
                .linkedFramework("Carbon"),
                .linkedFramework("QuartzCore"),
                .linkedFramework("SwiftUI"),
            ]
        ),
        .testTarget(
            name: "BipOverlayTests",
            dependencies: ["BipOverlayCore"],
            path: "Tests/BipOverlayTests"
        ),
    ]
)
