import XCTest
@testable import JARVISPairingCore

final class PairingCodeTests: XCTestCase {
    func testParsesPinnedCloudPairingCode() throws {
        let fingerprint = String(repeating: "ab", count: 32)
        let code = try PairingCode(
            "jarvis-cloud://jarvis.example.com:7443/abcdefghijklmnopqrstuvwxyz123456#\(fingerprint)"
        )

        XCTAssertEqual(code.host, "jarvis.example.com")
        XCTAssertEqual(code.port, 7443)
        XCTAssertEqual(code.secret, "abcdefghijklmnopqrstuvwxyz123456")
        XCTAssertEqual(code.fingerprint, fingerprint)
        XCTAssertEqual(code.baseURL.absoluteString, "https://jarvis.example.com:7443/v1")
    }

    func testParsesIPv4AddressAndColonSeparatedFingerprint() throws {
        let fingerprint = String(repeating: "cd", count: 32)
        let grouped = stride(from: 0, to: fingerprint.count, by: 2)
            .map { index in
                let start = fingerprint.index(fingerprint.startIndex, offsetBy: index)
                let end = fingerprint.index(start, offsetBy: 2)
                return String(fingerprint[start..<end])
            }
            .joined(separator: ":")

        let code = try PairingCode(
            "jarvis-cloud://203.0.113.10:7443/abcdefghijklmnopqrstuvwxyz123456#\(grouped)"
        )
        XCTAssertEqual(code.host, "203.0.113.10")
        XCTAssertEqual(code.fingerprint, fingerprint)
    }

    func testRejectsWrongSchemeAndMissingPort() {
        XCTAssertThrowsError(try PairingCode(
            "https://jarvis.example.com:7443/abcdefghijklmnopqrstuvwxyz123456#\(String(repeating: "ab", count: 32))"
        ))
        XCTAssertThrowsError(try PairingCode(
            "jarvis-cloud://jarvis.example.com/abcdefghijklmnopqrstuvwxyz123456#\(String(repeating: "ab", count: 32))"
        ))
    }

    func testRejectsShortSecretAndMalformedFingerprint() {
        XCTAssertThrowsError(try PairingCode(
            "jarvis-cloud://jarvis.example.com:7443/short#\(String(repeating: "ab", count: 32))"
        ))
        XCTAssertThrowsError(try PairingCode(
            "jarvis-cloud://jarvis.example.com:7443/abcdefghijklmnopqrstuvwxyz123456#not-a-fingerprint"
        ))
    }

    func testWhitespaceAroundCodeIsIgnored() throws {
        let fingerprint = String(repeating: "ef", count: 32)
        let code = try PairingCode(
            " \n jarvis-cloud://jarvis.example.com:7443/abcdefghijklmnopqrstuvwxyz123456#\(fingerprint) \n"
        )
        XCTAssertEqual(code.host, "jarvis.example.com")
    }
}
