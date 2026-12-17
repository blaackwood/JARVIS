// swift-tools-version: 5.9
import PackageDescription

let package = Package(
    name: "JARVISPairingCore",
    platforms: [.macOS(.v13)],
    products: [
        .library(name: "JARVISPairingCore", targets: ["JARVISPairingCore"])
    ],
    targets: [
        .target(
            name: "JARVISPairingCore",
            path: "Sources",
            sources: ["PairingCode.swift"]
        ),
        .testTarget(
            name: "JARVISPairingCoreTests",
            dependencies: ["JARVISPairingCore"],
            path: "Tests"
        )
    ]
)
