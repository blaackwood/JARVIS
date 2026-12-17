import Combine
import Foundation

struct ChatMessage: Identifiable {
    enum Role {
        case user
        case assistant
    }

    let id = UUID()
    let role: Role
    let text: String
}

@MainActor
final class AppModel: ObservableObject {
    @Published private(set) var connection: JARVISConnection?
    @Published private(set) var messages: [ChatMessage] = []
    @Published private(set) var isConnecting = false
    @Published private(set) var isSending = false
    @Published var errorMessage: String?
    @Published private(set) var assistantName = "JARVIS"

    private var client: JARVISAPIClient?
    private var lastEventSequence = 0

    init() {
        if let saved = try? KeychainStore.load() {
            connection = saved
            assistantName = saved.assistantName
            client = JARVISAPIClient(connection: saved)
            lastEventSequence = UserDefaults.standard.integer(forKey: eventSequenceKey(saved.deviceID))
        }
    }

    var isPaired: Bool { connection != nil }

    func connect(pairingCode rawCode: String) async {
        guard !isConnecting else { return }
        isConnecting = true
        errorMessage = nil
        defer { isConnecting = false }

        do {
            let code = try PairingCode(rawCode)
            let paired = try await JARVISAPIClient.pair(
                code: code,
                deviceName: "iPhone"
            )
            do {
                try KeychainStore.save(paired)
            } catch {
                let temporaryClient = JARVISAPIClient(connection: paired)
                try? await temporaryClient.unpair()
                throw error
            }
            connection = paired
            assistantName = paired.assistantName
            client = JARVISAPIClient(connection: paired)
            lastEventSequence = UserDefaults.standard.integer(forKey: eventSequenceKey(paired.deviceID))
            await refreshHistory()
        } catch {
            errorMessage = error.localizedDescription
        }
    }

    func disconnect() async {
        if let client {
            do {
                try await client.unpair()
            } catch JARVISError.unauthorized {
                // The server has already revoked this device; local cleanup is safe.
            } catch {
                errorMessage = "Não foi possível confirmar a revogação. O vínculo foi mantido para você tentar novamente: " + error.localizedDescription
                return
            }
        }
        if let connection {
            UserDefaults.standard.removeObject(forKey: eventSequenceKey(connection.deviceID))
        }
        KeychainStore.delete()
        connection = nil
        client = nil
        messages = []
        lastEventSequence = 0
        assistantName = "JARVIS"
        errorMessage = nil
    }
    func sendMessage(_ text: String) async -> String? {
        let cleaned = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !cleaned.isEmpty, let client, !isSending else { return nil }

        isSending = true
        errorMessage = nil
        defer { isSending = false }

        do {
            let response = try await client.sendMessage(cleaned)
            messages = response.messages.map {
                ChatMessage(role: $0.role == "user" ? .user : .assistant, text: $0.text)
            }
            return response.reply
        } catch {
            errorMessage = error.localizedDescription
            return nil
        }
    }

    func refreshHistory() async {
        guard let client else { return }
        do {
            let response = try await client.history()
            messages = response.messages.map {
                ChatMessage(role: $0.role == "user" ? .user : .assistant, text: $0.text)
            }
        } catch {
            errorMessage = error.localizedDescription
        }
    }

    func refreshEvents() async {
        guard let client else { return }
        do {
            let response = try await client.events(after: lastEventSequence)
            lastEventSequence = max(lastEventSequence, response.sequence)
            if let connection {
                UserDefaults.standard.set(lastEventSequence, forKey: eventSequenceKey(connection.deviceID))
            }
            for event in response.events {
                messages.append(ChatMessage(role: .assistant, text: event.text))
            }
        } catch {
            // A temporary network loss should not interrupt the foreground chat.
        }
    }

    private func eventSequenceKey(_ deviceID: String) -> String {
        "jarvis.mobile.lastEventSequence." + deviceID
    }

    func reportError(_ error: Error) {
        errorMessage = error.localizedDescription
    }

    func clearError() {
        errorMessage = nil
    }
}
