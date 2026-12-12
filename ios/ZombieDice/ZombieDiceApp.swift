import SwiftUI

@main
struct ZombieDiceApp: App {
    @StateObject private var mesa = Mesa()
    var body: some Scene {
        WindowGroup {
            ContentView().environmentObject(mesa).preferredColorScheme(.dark)
        }
    }
}

/// Guarda a partida e a salva a cada ação, para continuar depois (R9).
@MainActor
final class Mesa: ObservableObject {
    @Published private(set) var partida: Partida?
    private var rng = SystemRandomNumberGenerator()
    private let chave = "partida-salva"

    init() {
        if let dados = UserDefaults.standard.data(forKey: chave) {
            partida = try? JSONDecoder().decode(Partida.self, from: dados)
        }
    }

    func comecar(_ nomes: [String]) throws {
        var p = try Partida(jogadores: nomes)
        p.avancar(using: &rng)
        partida = p
        salvar()
    }

    func rolar() {
        guard var p = partida, let nome = p.jogadorAtual else { return }
        _ = p.lancar(using: &rng)
        switch p.status(de: nome) {
        case .eliminado: p.eliminar(); p.avancar(using: &rng)
        case .vencedor: p.finalizarVitoria()
        case .jogando: break
        }
        partida = p
        salvar()
    }

    func parar() {
        guard var p = partida else { return }
        p.pararTurno()
        p.avancar(using: &rng)
        partida = p
        salvar()
    }

    func encerrar() {
        partida = nil
        UserDefaults.standard.removeObject(forKey: chave)
    }

    private func salvar() {
        if let p = partida, let dados = try? JSONEncoder().encode(p) {
            UserDefaults.standard.set(dados, forKey: chave)
        }
    }
}
