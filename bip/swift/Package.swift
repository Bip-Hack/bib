// swift-tools-version: 6.0
import PackageDescription

let package = Package(
    name: "BipNative",
    platforms: [
        .macOS(.v15),
    ],
    products: [
        .library(
            name: "BipNativeCore",
            targets: ["BipNativeCore"]
        ),
        .executable(
            name: "BipNative",
            targets: ["BipNative"]
        ),
    ],
    targets: [
        .target(
            name: "BipNativeCore",
            path: "Sources/BipNativeCore",
            linkerSettings: [
                .linkedFramework("AppKit"),
                .linkedFramework("ApplicationServices"),
                .linkedFramework("AudioToolbox"),
                .linkedFramework("AVFoundation"),
                .linkedFramework("Carbon"),
                .linkedFramework("CoreAudio"),
                .linkedFramework("CoreGraphics"),
                .linkedFramework("CoreWLAN"),
                .linkedFramework("EventKit"),
                .linkedFramework("Network"),
                .linkedFramework("ScreenCaptureKit"),
                .linkedFramework("UniformTypeIdentifiers"),
                .linkedFramework("Vision"),
            ]
        ),
        .executableTarget(
            name: "BipNative",
            dependencies: ["BipNativeCore"],
            path: "Sources/BipNative"
        ),
        .testTarget(
            name: "BipNativeTests",
            dependencies: ["BipNativeCore"],
            path: "Tests/BipNativeTests"
        ),
    ]
)
