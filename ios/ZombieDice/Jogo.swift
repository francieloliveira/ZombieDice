// Lógica do Zombie Dice, portada de jogo.py.
// Sem interface: a View só chama as ações e desenha o estado.

import Foundation

enum Face: String, Codable { case cerebro, passo, tiro }

enum CorDado: String, Codable, CaseIterable {
    case verde = "Verde", amarelo = "Amarelo", vermelho = "Vermelho"

    // R3: verde tem mais cérebros, vermelho mais tiros, amarelo equilibrado.
    var faces: [Face] {
        switch self {
        case .verde: return [.cerebro, .passo, .cerebro, .tiro, .passo, .cerebro]     // 3C 2P 1T
        case .amarelo: return [.tiro, .passo, .cerebro, .tiro, .passo, .cerebro]      // 2C 2P 2T
        case .vermelho: return [.tiro, .passo, .tiro, .cerebro, .passo, .tiro]        // 1C 2P 3T
        }
    }
}

struct Contagem: Codable, Equatable {
    var cerebro = 0, passo = 0, tiro = 0
    mutating func somar(_ f: Face) {
        switch f { case .cerebro: cerebro += 1; case .passo: passo += 1; case .tiro: tiro += 1 }
    }
}

struct DadoLancado: Codable, Equatable { let cor: CorDado; let face: Face }

enum Regras {
    static let dadosPorLancamento = 3     // R4
    static let pontuacaoVitoria = 13
    static let tirosParaEliminar = 3      // R6

    // R1: 6 verdes, 4 amarelos e 3 vermelhos.
    static func novoCopo() -> [CorDado] {
        Array(repeating: .verde, count: 6) + Array(repeating: .amarelo, count: 4) + Array(repeating: .vermelho, count: 3)
    }
}

enum StatusJogador { case jogando, eliminado, vencedor }

struct Partida: Codable {
    private(set) var jogadores: [String]
    private(set) var placar: [String: Contagem]
    private(set) var copo = Regras.novoCopo()
    private(set) var vencedor: String?
    private(set) var eliminados: [String] = []
    private(set) var jogados: Set<String> = []
    private(set) var jogadorAtual: String?
    private(set) var turno = Contagem()
    private(set) var dadosPasso: [CorDado] = []
    private(set) var ultimoLancamento: [DadoLancado] = []

    init(jogadores nomes: [String]) throws {
        guard nomes.count >= 2 else { throw ErroPartida.poucosJogadores }
        guard Set(nomes).count == nomes.count else { throw ErroPartida.nomeDuplicado }
        jogadores = nomes
        placar = Dictionary(uniqueKeysWithValues: nomes.map { ($0, Contagem()) })
    }

    /// Próximo jogador ao acaso entre quem não foi eliminado e ainda não jogou na rodada.
    func proximoJogador<R: RandomNumberGenerator>(using rng: inout R) -> String? {
        guard vencedor == nil else { return nil }
        return jogadores.filter { !eliminados.contains($0) && !jogados.contains($0) }.randomElement(using: &rng)
    }

    mutating func iniciarTurno(_ nome: String) {
        precondition(!eliminados.contains(nome) && vencedor == nil)
        jogadorAtual = nome
        turno = Contagem()
        dadosPasso = []
        ultimoLancamento = []
    }

    /// R4/R5: relança os dados de passo e completa a mão com dados do tubo até 3.
    mutating func lancar<R: RandomNumberGenerator>(using rng: inout R) -> [DadoLancado] {
        precondition(jogadorAtual != nil, "não há turno iniciado")
        var dados = dadosPasso
        dadosPasso = []
        let faltam = Regras.dadosPorLancamento - dados.count
        if faltam > 0 {
            if copo.count < faltam { copo = Regras.novoCopo() }
            for _ in 0..<faltam { dados.append(copo.remove(at: Int.random(in: 0..<copo.count, using: &rng))) }
        }
        let resultado = dados.map { DadoLancado(cor: $0, face: $0.faces.randomElement(using: &rng)!) }
        for d in resultado {
            turno.somar(d.face)
            if d.face == .passo { dadosPasso.append(d.cor) }
        }
        ultimoLancamento = resultado
        return resultado
    }

    func placarComTurno() -> [String: Contagem] {
        var p = placar
        if let n = jogadorAtual {
            p[n]!.cerebro += turno.cerebro; p[n]!.passo += turno.passo; p[n]!.tiro += turno.tiro
        }
        return p
    }

    func status(de nome: String) -> StatusJogador {
        var c = placar[nome]!
        if nome == jogadorAtual { c.cerebro += turno.cerebro; c.tiro += turno.tiro }
        if c.tiro >= Regras.tirosParaEliminar { return .eliminado }   // R6 tem precedência
        if c.cerebro >= Regras.pontuacaoVitoria { return .vencedor }
        return .jogando
    }

    /// R7: soma os cérebros do turno e zera os tiros.
    mutating func pararTurno() {
        guard let nome = jogadorAtual else { return }
        placar[nome]!.cerebro += turno.cerebro
        placar[nome]!.tiro = 0
        encerrarTurno(nome)
    }

    mutating func eliminar() {
        guard let nome = jogadorAtual else { return }
        if !eliminados.contains(nome) { eliminados.append(nome) }
        acumularTurno(nome)
        encerrarTurno(nome)
    }

    mutating func finalizarVitoria() {
        guard let nome = jogadorAtual else { return }
        acumularTurno(nome)
        encerrarTurno(nome)
        vencedor = nome
    }

    /// Passa a vez; abre nova rodada quando todos jogaram.
    mutating func avancar<R: RandomNumberGenerator>(using rng: inout R) {
        guard vencedor == nil else { return }
        var proximo = proximoJogador(using: &rng)
        if proximo == nil { jogados.removeAll(); proximo = proximoJogador(using: &rng) }
        if let proximo { iniciarTurno(proximo) }
    }

    private mutating func acumularTurno(_ nome: String) {
        placar[nome]!.cerebro += turno.cerebro
        placar[nome]!.passo += turno.passo
        placar[nome]!.tiro += turno.tiro
    }

    private mutating func encerrarTurno(_ nome: String) {
        turno = Contagem()
        dadosPasso = []
        copo = Regras.novoCopo()
        jogadorAtual = nil
        jogados.insert(nome)
    }
}

enum ErroPartida: LocalizedError {
    case poucosJogadores, nomeDuplicado
    var errorDescription: String? {
        switch self {
        case .poucosJogadores: return "São necessários pelo menos 2 jogadores."
        case .nomeDuplicado: return "Há nomes de jogador repetidos."
        }
    }
}
