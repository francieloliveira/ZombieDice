"""Ranking global com Elo, guardado em SQLite (só biblioteca padrão).

Cada jogador é identificado por um `jogador_id` que o app gera e guarda no aparelho; o nome é
só o que aparece na tabela (fica o último usado). Todo mundo começa com ELO_INICIAL.

Partida com vencedor: o vencedor "ganha" de cada outro jogador da sala, em confrontos de Elo
com K dividido pelo número de adversários. Vencer quem tem Elo maior vale mais; perder para quem
tem Elo menor custa mais. Partida em que todos foram eliminados conta como jogada, sem mexer no Elo.
"""

import re
import sqlite3
import threading
import time

ELO_INICIAL = 1000.0
K = 32.0
_ID_VALIDO = re.compile(r"^[A-Za-z0-9-]{8,64}$")


def id_valido(jogador_id):
    return isinstance(jogador_id, str) and bool(_ID_VALIDO.match(jogador_id))


def esperado(elo_a, elo_b):
    """Chance de A vencer B pela fórmula do Elo."""
    return 1.0 / (1.0 + 10 ** ((elo_b - elo_a) / 400.0))


def variacoes(elos, vencedor):
    """Variação de Elo de cada id, dado o Elo atual de cada um e o id do vencedor (ou None)."""
    delta = {jid: 0.0 for jid in elos}
    if vencedor is None or vencedor not in elos or len(elos) < 2:
        return delta
    k = K / (len(elos) - 1)
    for outro, elo in elos.items():
        if outro == vencedor:
            continue
        ganho = k * (1.0 - esperado(elos[vencedor], elo))
        delta[vencedor] += ganho
        delta[outro] -= ganho
    return delta


class Ranking:
    def __init__(self, caminho=":memory:"):
        self._db = sqlite3.connect(caminho, check_same_thread=False)
        self._trava = threading.Lock()
        with self._db:
            self._db.execute(
                "CREATE TABLE IF NOT EXISTS jogadores ("
                " id TEXT PRIMARY KEY, nome TEXT NOT NULL, elo REAL NOT NULL,"
                " partidas INTEGER NOT NULL DEFAULT 0, vitorias INTEGER NOT NULL DEFAULT 0,"
                " atualizado REAL NOT NULL)")

    def registrar_partida(self, participantes, vencedor_id=None):
        """Registra o fim de uma partida.

        `participantes`: lista de (jogador_id, nome), só quem tem id válido.
        Devolve {jogador_id: variação arredondada}.
        """
        participantes = [(jid, nome) for jid, nome in participantes if id_valido(jid)]
        if len(participantes) < 2:
            return {}
        agora = time.time()
        with self._trava, self._db:
            elos = {}
            for jid, nome in participantes:
                linha = self._db.execute("SELECT elo FROM jogadores WHERE id = ?", (jid,)).fetchone()
                elos[jid] = linha[0] if linha else ELO_INICIAL
            delta = variacoes(elos, vencedor_id)
            for jid, nome in participantes:
                self._db.execute(
                    "INSERT INTO jogadores (id, nome, elo, partidas, vitorias, atualizado)"
                    " VALUES (?, ?, ?, 1, ?, ?)"
                    " ON CONFLICT(id) DO UPDATE SET nome = excluded.nome, elo = excluded.elo,"
                    " partidas = partidas + 1, vitorias = vitorias + excluded.vitorias,"
                    " atualizado = excluded.atualizado",
                    (jid, nome, elos[jid] + delta[jid], 1 if jid == vencedor_id else 0, agora))
        return {jid: round(valor) for jid, valor in delta.items()}

    def top(self, limite=50):
        limite = max(1, min(int(limite), 200))
        with self._trava:
            linhas = self._db.execute(
                "SELECT nome, elo, partidas, vitorias FROM jogadores"
                " ORDER BY elo DESC, vitorias DESC, atualizado ASC LIMIT ?", (limite,)).fetchall()
        return [{"posicao": i + 1, "nome": nome, "elo": round(elo), "partidas": partidas, "vitorias": vitorias}
                for i, (nome, elo, partidas, vitorias) in enumerate(linhas)]

    def jogador(self, jogador_id):
        """Posição e números de um jogador, ou None se ele nunca terminou uma partida."""
        if not id_valido(jogador_id):
            return None
        with self._trava:
            linha = self._db.execute(
                "SELECT nome, elo, partidas, vitorias, atualizado FROM jogadores WHERE id = ?",
                (jogador_id,)).fetchone()
            if not linha:
                return None
            nome, elo, partidas, vitorias, atualizado = linha
            acima = self._db.execute(
                "SELECT COUNT(*) FROM jogadores WHERE elo > ? OR (elo = ? AND"
                " (vitorias > ? OR (vitorias = ? AND atualizado < ?)))",
                (elo, elo, vitorias, vitorias, atualizado)).fetchone()[0]
        return {"posicao": acima + 1, "nome": nome, "elo": round(elo), "partidas": partidas, "vitorias": vitorias}
