// swift-tools-version: 6.0
import PackageDescription

let package = Package(
    name: "PhaseCodex",
    platforms: [.macOS(.v13)],
    dependencies: [
        .package(url: "https://github.com/dduan/TOMLDecoder.git", exact: "0.4.5"),
    ],
    targets: [
        .executableTarget(name: "PhaseCodex", dependencies: ["TOMLDecoder"]),
        .testTarget(name: "PhaseCodexTests", dependencies: ["PhaseCodex"]),
    ],
    swiftLanguageModes: [.v5]
)
