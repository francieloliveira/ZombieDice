import SwiftUI

struct ContentView: View {
    @EnvironmentObject var mesa: Mesa
    var body: some View {
        NavigationStack {
            Group {
                if let p = mesa.partida { MesaView(partida: p) } else { NovaPartidaView() }
            }
            .navigationTitle("🧟 Zombie Dice")
        }
    }
}

struct NovaPartidaView: View {
    @EnvironmentObject var mesa: Mesa
    @State private var nomes = ["", ""]
    @State private var erro: String?

    var body: some View {
        Form {
            Section {
                Text("Coma 13 cérebros. Três tiros no mesmo turno e você está fora.")
                    .foregroundStyle(.secondary)
            }
            Section("Jogadores (2 a 8)") {
                ForEach(nomes.indices, id: \.self) { i in
                    TextField("Jogador \(i + 1)", text: $nomes[i])
                        .textInputAutocapitalization(.words)
                }
                .onDelete { if nomes.count > 2 { nomes.remove(atOffsets: $0) } }
                if nomes.count < 8 {
                    Button("Adicionar jogador", systemImage: "plus") { nomes.append("") }
                }
            }
            if let erro { Text(erro).foregroundStyle(.red) }
            Button("Começar partida") {
                let lista = nomes.map { $0.trimmingCharacters(in: .whitespaces) }.filter { !$0.isEmpty }
                do { try mesa.comecar(lista); erro = nil } catch { self.erro = error.localizedDescription }
            }
            .frame(maxWidth: .infinity)
            .fontWeight(.semibold)
        }
    }
}

struct MesaView: View {
    @EnvironmentObject var mesa: Mesa
    let partida: Partida
    @State private var confirmarFim = false

    var body: some View {
        ScrollView {
            VStack(spacing: 16) {
                cabecalho
                HStack(spacing: 12) {
                    ForEach(Array(partida.ultimoLancamento.enumerated()), id: \.offset) { _, d in DadoView(dado: d) }
                }
                .frame(minHeight: 92)
                .animation(.spring, value: partida.ultimoLancamento)

                if partida.jogadorAtual != nil {
                    let t = partida.turno
                    Text("Neste turno: \(t.cerebro) 🧠  ·  \(t.passo) 👣  ·  \(t.tiro) 💥")
                        .font(.headline)
                    HStack {
                        Button { mesa.rolar() } label: { Text("Rolar").frame(maxWidth: .infinity) }
                            .buttonStyle(.borderedProminent).tint(.green)
                        Button { mesa.parar() } label: { Text("Parar").frame(maxWidth: .infinity) }
                            .buttonStyle(.bordered)
                    }
                    .controlSize(.large)
                }
                placarView
            }
            .padding()
        }
        .toolbar {
            Button(partida.vencedor == nil ? "Encerrar" : "Nova partida") {
                if partida.vencedor == nil { confirmarFim = true } else { mesa.encerrar() }
            }
        }
        .confirmationDialog("Encerrar a partida? O progresso será perdido.", isPresented: $confirmarFim, titleVisibility: .visible) {
            Button("Encerrar", role: .destructive) { mesa.encerrar() }
        }
    }

    @ViewBuilder private var cabecalho: some View {
        if let v = partida.vencedor {
            Text("🏆 \(v) venceu!").font(.largeTitle.bold())
        } else if let atual = partida.jogadorAtual {
            VStack {
                Text("Vez de").foregroundStyle(.secondary)
                Text(atual).font(.largeTitle.bold())
            }
        } else {
            Text("Todos foram eliminados.").font(.title2)
        }
    }

    private var placarView: some View {
        let placar = partida.placarComTurno()
        return VStack(alignment: .leading, spacing: 8) {
            Text("Placar").font(.headline)
            ForEach(partida.jogadores, id: \.self) { (nome: String) in
                LinhaPlacar(nome: nome, contagem: placar[nome] ?? Contagem(),
                            fora: partida.eliminados.contains(nome), daVez: nome == partida.jogadorAtual)
            }
        }
        .padding()
        .background(.quaternary, in: RoundedRectangle(cornerRadius: 14))
    }
}

struct LinhaPlacar: View {
    let nome: String
    let contagem: Contagem
    let fora: Bool
    let daVez: Bool
    var body: some View {
        HStack {
            Text(nome).strikethrough(fora).foregroundColor(fora ? .secondary : (daVez ? .green : .primary))
            Spacer()
            Text("\(contagem.cerebro) 🧠").monospacedDigit()
            Text("\(contagem.tiro) 💥").monospacedDigit().frame(width: 56, alignment: .trailing)
        }
    }
}

struct DadoView: View {
    let dado: DadoLancado
    var body: some View {
        VStack(spacing: 2) {
            Text(icone).font(.system(size: 38))
            Text(dado.cor.rawValue).font(.caption2.bold())
        }
        .frame(width: 88, height: 88)
        .background(cor, in: RoundedRectangle(cornerRadius: 16))
        .foregroundStyle(dado.cor == .vermelho ? .white : .black)
    }
    private var icone: String {
        switch dado.face { case .cerebro: "🧠"; case .passo: "👣"; case .tiro: "💥" }
    }
    private var cor: Color {
        switch dado.cor {
        case .verde: Color(red: 0.48, green: 0.75, blue: 0.26)
        case .amarelo: Color(red: 0.91, green: 0.77, blue: 0.28)
        case .vermelho: Color(red: 0.84, green: 0.27, blue: 0.27)
        }
    }
}
