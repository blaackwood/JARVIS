import CryptoKit
import Foundation
import Security

struct MobileMessage: Decodable, Identifiable {
    let role: String
    let text: String
    var id: String { UUID().uuidString }
}

struct MobileChatResponse: Decodable {
    let reply: String
    let messages: [MobileMessage]
}

struct MobileHistoryResponse: Decodable {
    let messages: [MobileMessage]
}

struct MobileEvent: Decodable, Identifiable {
    let seq: Int
    let id: String
    let at: Double
    let kind: String
    let text: String
}

struct MobileEventsResponse: Decodable {
    let events: [MobileEvent]
    let sequence: Int
}

private struct RegistrationResponse: Decodable {
    let device_id: String
    let device_token: String
}

private struct ServerHello: Decodable {
    let name: String
}

private struct UnpairResponse: Decodable {
    let revoked: Bool
}

private struct APIError: Decodable {
    let error: String?
}

enum JARVISError: LocalizedError {
    case unauthorized
    case invalidResponse
    case server(String)
    case certificatePinMismatch
    case certificateRejected

    var errorDescription: String? {
        switch self {
        case .unauthorized:
            return "Este iPhone não está mais autorizado pelo JARVIS."
        case .invalidResponse:
            return "O servidor retornou uma resposta inválida."
        case .server(let message):
            return message
        case .certificatePinMismatch:
            return "A identidade criptográfica do servidor não corresponde ao código de pareamento. A conexão foi bloqueada."
        case .certificateRejected:
            return "O certificado HTTPS do servidor não pôde ser validado."
        }
    }
}

private final class PinnedSessionDelegate: NSObject, URLSessionDelegate {
    private let expectedFingerprint: String
    private let host: String
    private let failureLock = NSLock()
    private var recordedFailure: JARVISError?

    init(fingerprint: String, host: String) {
        self.expectedFingerprint = fingerprint.lowercased()
        self.host = host
    }

    func consumeFailure() -> JARVISError? {
        failureLock.lock()
        defer { failureLock.unlock() }
        let failure = recordedFailure
        recordedFailure = nil
        return failure
    }

    private func recordFailure(_ error: JARVISError) {
        failureLock.lock()
        recordedFailure = error
        failureLock.unlock()
    }

    func urlSession(
        _ session: URLSession,
        didReceive challenge: URLAuthenticationChallenge,
        completionHandler: @escaping (URLSession.AuthChallengeDisposition, URLCredential?) -> Void
    ) {
        guard challenge.protectionSpace.authenticationMethod == NSURLAuthenticationMethodServerTrust,
              let trust = challenge.protectionSpace.serverTrust,
              let chain = SecTrustCopyCertificateChain(trust) as? [SecCertificate],
              let certificate = chain.first else {
            recordFailure(.certificateRejected)
            completionHandler(.cancelAuthenticationChallenge, nil)
            return
        }

        let certificateData = SecCertificateCopyData(certificate) as Data
        let actualFingerprint = SHA256.hash(data: certificateData)
            .map { String(format: "%02x", $0) }
            .joined()

        guard actualFingerprint == expectedFingerprint else {
            recordFailure(.certificatePinMismatch)
            completionHandler(.cancelAuthenticationChallenge, nil)
            return
        }

        SecTrustSetPolicies(trust, SecPolicyCreateSSL(true, host as CFString))
        SecTrustSetAnchorCertificates(trust, [certificate] as CFArray)
        SecTrustSetAnchorCertificatesOnly(trust, true)

        var trustError: CFError?
        guard SecTrustEvaluateWithError(trust, &trustError) else {
            recordFailure(.certificateRejected)
            completionHandler(.cancelAuthenticationChallenge, nil)
            return
        }

        completionHandler(.useCredential, URLCredential(trust: trust))
    }
}

final class JARVISAPIClient {
    private enum Credential {
        case root(String)
        case device(String)
    }

    private let baseURL: URL
    private let host: String
    private let credential: Credential
    private let delegate: PinnedSessionDelegate
    private let session: URLSession

    init(connection: JARVISConnection) {
        self.baseURL = connection.baseURL
        self.host = connection.host
        self.credential = .device(connection.deviceToken)
        self.delegate = PinnedSessionDelegate(
            fingerprint: connection.fingerprint,
            host: connection.host
        )
        let configuration = URLSessionConfiguration.ephemeral
        configuration.timeoutIntervalForRequest = 150
        configuration.timeoutIntervalForResource = 180
        self.session = URLSession(
            configuration: configuration,
            delegate: delegate,
            delegateQueue: nil
        )
    }

    private init(pairing: PairingCode) {
        self.baseURL = pairing.baseURL
        self.host = pairing.host
        self.credential = .root(pairing.secret)
        self.delegate = PinnedSessionDelegate(
            fingerprint: pairing.fingerprint,
            host: pairing.host
        )
        let configuration = URLSessionConfiguration.ephemeral
        configuration.timeoutIntervalForRequest = 150
        configuration.timeoutIntervalForResource = 180
        self.session = URLSession(
            configuration: configuration,
            delegate: delegate,
            delegateQueue: nil
        )
    }

    static func pair(code: PairingCode, deviceName: String) async throws -> JARVISConnection {
        let registrationClient = JARVISAPIClient(pairing: code)
        let registration: RegistrationResponse = try await registrationClient.post(
            "mobile/register",
            body: ["name": deviceName, "platform": "ios"]
        )

        var connection = JARVISConnection(
            host: code.host,
            port: code.port,
            fingerprint: code.fingerprint,
            deviceID: registration.device_id,
            deviceToken: registration.device_token,
            assistantName: "JARVIS"
        )

        let deviceClient = JARVISAPIClient(connection: connection)
        do {
            let hello: ServerHello = try await deviceClient.post("mobile/hello", body: [:])
            connection.assistantName = hello.name
            return connection
        } catch {
            try? await deviceClient.unpair()
            throw error
        }
    }

    func sendMessage(_ message: String) async throws -> MobileChatResponse {
        try await post("mobile/chat", body: ["message": message])
    }

    func history() async throws -> MobileHistoryResponse {
        try await post("mobile/history", body: [:])
    }

    func events(after sequence: Int) async throws -> MobileEventsResponse {
        try await post("mobile/events", body: ["after": sequence])
    }

    func unpair() async throws {
        let response: UnpairResponse = try await post("mobile/unpair", body: [:])
        guard response.revoked else {
            throw JARVISError.server("O servidor não confirmou a revogação deste iPhone.")
        }
    }

    private func post<T: Decodable>(_ route: String, body: [String: Any]) async throws -> T {
        var urlComponents = URLComponents(url: baseURL, resolvingAgainstBaseURL: false)!
        urlComponents.path = baseURL.path + "/" + route
        guard let url = urlComponents.url else { throw JARVISError.invalidResponse }
        var request = URLRequest(url: url, timeoutInterval: 150)
        request.httpMethod = "POST"
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.setValue("application/json", forHTTPHeaderField: "Accept")

        switch credential {
        case .root(let secret):
            request.setValue("Bearer \(secret)", forHTTPHeaderField: "Authorization")
        case .device(let token):
            request.setValue(token, forHTTPHeaderField: "X-JARVIS-Device")
        }

        request.httpBody = try JSONSerialization.data(withJSONObject: body)
        let data: Data
        let response: URLResponse
        do {
            (data, response) = try await session.data(for: request)
        } catch {
            if let pinFailure = delegate.consumeFailure() {
                throw pinFailure
            }
            throw error
        }

        guard let http = response as? HTTPURLResponse else {
            throw JARVISError.invalidResponse
        }
        guard (200..<300).contains(http.statusCode) else {
            if http.statusCode == 401 {
                throw JARVISError.unauthorized
            }
            let error = try? JSONDecoder().decode(APIError.self, from: data)
            throw JARVISError.server(error?.error ?? "O servidor respondeu HTTP \(http.statusCode).")
        }
        do {
            return try JSONDecoder().decode(T.self, from: data)
        } catch {
            throw JARVISError.server("Não foi possível interpretar a resposta do JARVIS.")
        }
    }
}
