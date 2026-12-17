import Foundation

struct PairingCode: Sendable {
    let host: String
    let port: Int
    let secret: String
    let fingerprint: String

    init(_ rawValue: String) throws {
        let compact = rawValue.filter { !$0.isWhitespace }
        guard let components = URLComponents(string: compact),
              components.scheme?.lowercased() == "jarvis-cloud",
              let host = components.host, !host.isEmpty,
              let port = components.port, (1...65535).contains(port),
              components.path.hasPrefix("/") else {
            throw PairingCodeError.invalidFormat
        }

        let secret = String(components.path.dropFirst())
        let fingerprint = (components.fragment ?? "")
            .replacingOccurrences(of: ":", with: "")
            .lowercased()

        guard secret.count >= 20,
              fingerprint.count == 64,
              fingerprint.allSatisfy({ $0.isHexDigit }) else {
            throw PairingCodeError.invalidCredentials
        }

        self.host = host
        self.port = port
        self.secret = secret
        self.fingerprint = fingerprint
    }

    var baseURL: URL {
        var components = URLComponents()
        components.scheme = "https"
        components.host = host
        components.port = port
        components.path = "/v1"
        return components.url!
    }
}

enum PairingCodeError: LocalizedError {
    case invalidFormat
    case invalidCredentials

    var errorDescription: String? {
        switch self {
        case .invalidFormat:
            return "Código inválido. Copie o código completo em JARVIS > Cloud Agent."
        case .invalidCredentials:
            return "O código está incompleto ou a impressão digital do servidor é inválida."
        }
    }
}
