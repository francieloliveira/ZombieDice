import XCTest
@testable import ZombieDice

/// Gerador determinístico para os testes.
struct SeqRNG: RandomNumberGenerator {
    var estado: UInt64
    mutating func next() -> UInt64 {
        estado &+= 0x9E3779B97F4A7C15
        var z = estado
        z = (z ^ (z >> 30)) &* 0xBF58476D1CE4E5B9
        z = (z ^ (z >> 27)) &* 0x94D049BB133111EB
        return z ^ (z >> 31)
    }
}

final class JogoTests: XCTestCase {
    func testCopoTem13DadosNasCoresDoReadme() {
        let copo = Regras.novoCopo()
        XCTAssertEqual(copo.count, 13)
        XCTAssertEqual(copo.filter { $0 == .verde }.count, 6)
        XCTAssertEqual(copo.filter { $0 == .amarelo }.count, 4)
        XCTAssertEqual(copo.filter { $0 == .vermelho }.count, 3)
    }

    func testFacesDosDados() {
        func conta(_ c: CorDado, _ f: Face) -> Int { c.faces.filter { $0 == f }.count }
        XCTAssertGreaterThan(conta(.verde, .cerebro), conta(.verde, .tiro))
        XCTAssertGreaterThan(conta(.vermelho, .tiro), conta(.vermelho, .cerebro))
        XCTAssertEqual(conta(.amarelo, .cerebro), conta(.amarelo, .tiro))
        XCTAssertEqual(conta(.amarelo, .passo), conta(.amarelo, .tiro))
    }

    func testPrecisaDeDoisJogadores() {
        XCTAssertThrowsError(try Partida(jogadores: ["Ana"]))
        XCTAssertThrowsError(try Partida(jogadores: ["Ana", "Ana"]))
    }

    func testCadaLancamentoTemTresDadosERelancaPassos() throws {
        var rng = SeqRNG(estado: 1)
        var p = try Partida(jogadores: ["Ana", "Bia"])
        p.avancar(using: &rng)
        for _ in 0..<20 {
            guard p.jogadorAtual != nil, p.status(de: p.jogadorAtual!) == .jogando else { break }
            let passosAntes = p.dadosPasso
            let r = p.lancar(using: &rng)
            XCTAssertEqual(r.count, 3)
            XCTAssertEqual(Array(r.prefix(passosAntes.count)).map(\.cor), passosAntes)
        }
    }

    func testPararSomaCerebrosEZeraTiros() throws {
        var rng = SeqRNG(estado: 7)
        var p = try Partida(jogadores: ["Ana", "Bia"])
        p.avancar(using: &rng)
        let nome = p.jogadorAtual!
        _ = p.lancar(using: &rng)
        let cerebros = p.turno.cerebro
        guard p.status(de: nome) == .jogando else { return }
        p.pararTurno()
        XCTAssertEqual(p.placar[nome]?.cerebro, cerebros)
        XCTAssertEqual(p.placar[nome]?.tiro, 0)
        XCTAssertNil(p.jogadorAtual)
    }

    func testEliminadoNaoVoltaAJogar() throws {
        var rng = SeqRNG(estado: 3)
        var p = try Partida(jogadores: ["Ana", "Bia", "Caio"])
        p.avancar(using: &rng)
        let nome = p.jogadorAtual!
        p.eliminar()
        for _ in 0..<30 {
            p.avancar(using: &rng)
            XCTAssertNotEqual(p.jogadorAtual, nome)
            p.pararTurno()
        }
    }

    func testPartidaSobreviveACodificacao() throws {
        var rng = SeqRNG(estado: 5)
        var p = try Partida(jogadores: ["Ana", "Bia"])
        p.avancar(using: &rng)
        _ = p.lancar(using: &rng)
        let copia = try JSONDecoder().decode(Partida.self, from: JSONEncoder().encode(p))
        XCTAssertEqual(copia.jogadorAtual, p.jogadorAtual)
        XCTAssertEqual(copia.turno, p.turno)
        XCTAssertEqual(copia.ultimoLancamento, p.ultimoLancamento)
    }
}
