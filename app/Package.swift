// swift-tools-version: 6.0

import PackageDescription

let package = Package(
    name: "Plov",
    platforms: [
        .macOS(.v14)
    ],
    products: [
        .library(name: "PlovCore", targets: ["PlovCore"]),
        .executable(name: "PlovApp", targets: ["PlovApp"])
    ],
    targets: [
        .target(
            name: "PlovCore",
            path: "Sources/PlovCore"
        ),
        .executableTarget(
            name: "PlovApp",
            dependencies: ["PlovCore"],
            path: "Sources/PlovApp",
            linkerSettings: [
                .unsafeFlags([
                    "-Xlinker", "-sectcreate",
                    "-Xlinker", "__TEXT",
                    "-Xlinker", "__info_plist",
                    "-Xlinker", "Info.plist"
                ])
            ]
        ),
        .testTarget(
            name: "PlovCoreTests",
            dependencies: ["PlovCore"],
            path: "Tests/PlovCoreTests"
        )
    ]
)
