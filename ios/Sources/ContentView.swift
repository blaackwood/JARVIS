import SwiftUI

struct ContentView: View {
    @EnvironmentObject private var model: AppModel

    var body: some View {
        Group {
            if model.isPaired {
                ChatView()
            } else {
                PairingView()
            }
        }
        .tint(Color.cyan)
        .alert("JARVIS", isPresented: Binding(
            get: { model.errorMessage != nil },
            set: { if !$0 { model.clearError() } }
        )) {
            Button("OK", role: .cancel) { model.clearError() }
        } message: {
            Text(model.errorMessage ?? "")
        }
    }
}

struct PairingView: View {
    @EnvironmentObject private var model: AppModel
    @State private var pairingCode = ""

    var body: some View {
        ZStack {
            Color(red: 0.025, green: 0.04, blue: 0.07).ignoresSafeArea()
            VStack(spacing: 24) {
                Spacer()
                Image(systemName: "waveform.circle.fill")
                    .font(.system(size: 76, weight: .light))
                    .foregroundStyle(.cyan)
                VStack(spacing: 8) {
                    Text("JARVIS")
                        .font(.system(size: 34, weight: .semibold, design: .rounded))
                        .tracking(5)
                    Text("Seu assistente, agora no iPhone.")
                        .font(.subheadline)
                        .foregroundStyle(.secondary)
                }

                VStack(alignment: .leading, spacing: 12) {
                    Text("CONECTAR DISPOSITIVO")
                        .font(.caption.weight(.semibold))
                        .tracking(1.5)
                        .foregroundStyle(.cyan)
                    Text("No JARVIS Desktop, abra as configurações do Cloud Agent e copie o código de pareamento.")
                        .font(.subheadline)
                        .foregroundStyle(.secondary)
                    TextEditor(text: $pairingCode)
                        .scrollContentBackground(.hidden)
                        .padding(10)
                        .frame(minHeight: 112)
                        .background(Color.white.opacity(0.06))
                        .clipShape(RoundedRectangle(cornerRadius: 14))
                        .overlay(RoundedRectangle(cornerRadius: 14).stroke(Color.white.opacity(0.12)))
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                    Button {
                        Task { await model.connect(pairingCode: pairingCode) }
                    } label: {
                        HStack(spacing: 10) {
                            if model.isConnecting {
                                ProgressView().tint(.black)
                            } else {
                                Image(systemName: "link")
                            }
                            Text(model.isConnecting ? "Conectando..." : "Conectar ao JARVIS")
                                .fontWeight(.semibold)
                        }
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, 15)
                        .foregroundStyle(.black)
                        .background(Color.cyan)
                        .clipShape(RoundedRectangle(cornerRadius: 14))
                    }
                    .disabled(model.isConnecting || pairingCode.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                }
                .padding(20)
                .background(Color.white.opacity(0.045))
                .clipShape(RoundedRectangle(cornerRadius: 22))
                Spacer()
                Text("A conexão usa HTTPS com certificado fixado e uma credencial exclusiva deste iPhone.")
                    .font(.caption2)
                    .multilineTextAlignment(.center)
                    .foregroundStyle(.secondary)
                    .padding(.horizontal, 24)
                    .padding(.bottom, 12)
            }
            .padding(.horizontal, 20)
        }
    }
}

struct ChatView: View {
    @EnvironmentObject private var model: AppModel
    @StateObject private var speech = SpeechController()
    @State private var draft = ""

    var body: some View {
        VStack(spacing: 0) {
            header
            Divider().overlay(Color.white.opacity(0.08))
            conversation
            composer
        }
        .background(Color(red: 0.025, green: 0.04, blue: 0.07))
        .task {
            await model.refreshHistory()
            while !Task.isCancelled {
                await model.refreshEvents()
                try? await Task.sleep(nanoseconds: 4_000_000_000)
            }
        }
        .onDisappear { speech.stop() }
    }

    private var header: some View {
        HStack(spacing: 12) {
            Image(systemName: "waveform.circle.fill")
                .font(.system(size: 31))
                .foregroundStyle(.cyan)
            VStack(alignment: .leading, spacing: 2) {
                Text(model.assistantName)
                    .font(.headline)
                Text("CONECTADO AO NÚCLEO")
                    .font(.system(size: 9, weight: .semibold))
                    .tracking(1.4)
                    .foregroundStyle(.green)
            }
            Spacer()
            Menu {
                Button(role: .destructive) {
                    Task { await model.disconnect() }
                } label: {
                    Label("Desconectar iPhone", systemImage: "link.badge.minus")
                }
            } label: {
                Image(systemName: "ellipsis.circle")
                    .font(.title3)
                    .foregroundStyle(.secondary)
                    .padding(8)
            }
        }
        .padding(.horizontal, 18)
        .padding(.vertical, 12)
    }

    private var conversation: some View {
        ScrollViewReader { proxy in
            ScrollView {
                LazyVStack(spacing: 16) {
                    if model.messages.isEmpty {
                        VStack(spacing: 10) {
                            Image(systemName: "sparkles")
                                .font(.system(size: 34))
                                .foregroundStyle(.cyan)
                            Text("À sua disposição.")
                                .font(.title3.weight(.medium))
                            Text("Converse por texto ou toque no microfone para falar com o JARVIS.")
                                .font(.subheadline)
                                .foregroundStyle(.secondary)
                                .multilineTextAlignment(.center)
                        }
                        .padding(.top, 80)
                        .padding(.horizontal, 40)
                    }
                    ForEach(model.messages) { message in
                        MessageBubble(message: message)
                            .id(message.id)
                    }
                    if model.isSending {
                        HStack {
                            ProgressView().tint(.cyan)
                            Text("JARVIS está processando...")
                                .font(.caption)
                                .foregroundStyle(.secondary)
                            Spacer()
                        }
                        .padding(.horizontal, 6)
                    }
                }
                .padding(16)
            }
            .onChange(of: model.messages.count) { _ in
                if let last = model.messages.last {
                    withAnimation(.easeOut(duration: 0.2)) {
                        proxy.scrollTo(last.id, anchor: .bottom)
                    }
                }
            }
        }
    }

    private var composer: some View {
        HStack(alignment: .bottom, spacing: 10) {
            Button {
                Task {
                    if speech.isRecording {
                        speech.stop()
                    } else {
                        do {
                            try await speech.start { draft = $0 }
                        } catch {
                            model.reportError(error)
                        }
                    }
                }
            } label: {
                Image(systemName: speech.isRecording ? "stop.fill" : "mic.fill")
                    .font(.system(size: 18, weight: .semibold))
                    .foregroundStyle(speech.isRecording ? .black : .cyan)
                    .frame(width: 44, height: 44)
                    .background(speech.isRecording ? Color.cyan : Color.cyan.opacity(0.12))
                    .clipShape(Circle())
            }
            .accessibilityLabel(speech.isRecording ? "Parar gravação" : "Falar com JARVIS")

            TextField("Fale com o JARVIS...", text: $draft, axis: .vertical)
                .lineLimit(1...5)
                .padding(.horizontal, 14)
                .padding(.vertical, 11)
                .background(Color.white.opacity(0.07))
                .clipShape(RoundedRectangle(cornerRadius: 18))
                .disabled(model.isSending)

            Button {
                Task {
                    speech.stop()
                    let text = draft
                    draft = ""
                    if let answer = await model.sendMessage(text) {
                        speech.speak(answer)
                    }
                }
            } label: {
                Image(systemName: "arrow.up")
                    .font(.system(size: 17, weight: .bold))
                    .foregroundStyle(.black)
                    .frame(width: 44, height: 44)
                    .background(Color.cyan)
                    .clipShape(Circle())
            }
            .disabled(model.isSending || draft.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
            .accessibilityLabel("Enviar mensagem")
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 12)
        .background(Color.black.opacity(0.25))
    }
}

private struct MessageBubble: View {
    let message: ChatMessage

    var body: some View {
        HStack {
            if message.role == .assistant { bubble }
            else { Spacer(minLength: 44); bubble }
            if message.role == .assistant { Spacer(minLength: 44) }
        }
    }

    private var bubble: some View {
        Text(message.text)
            .font(.body)
            .textSelection(.enabled)
            .padding(.horizontal, 14)
            .padding(.vertical, 11)
            .foregroundStyle(message.role == .user ? .black : .white)
            .background(message.role == .user ? Color.cyan : Color.white.opacity(0.075))
            .clipShape(RoundedRectangle(cornerRadius: 18))
    }
}
