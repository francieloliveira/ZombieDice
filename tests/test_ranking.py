"""Testes do ranking com Elo e do registro no fim da partida."""

import asyncio
import json
import os
import random
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import ranking
from servidor import ErroAcao, ServidorHTTPWebSocket, ServidorPartidas

ANA, BIA, CAIO = "id-ana-0001", "id-bia-0002", "id-caio-003"


class TestElo(unittest.TestCase):
    def test_vencer_alguem_melhor_vale_mais(self):
        contra_igual = ranking.variacoes({"a": 1000, "b": 1000}, "a")
        contra_melhor = ranking.variacoes({"a": 1000, "b": 1400}, "a")
        self.assertAlmostEqual(contra_igual["a"], 16)
        self.assertGreater(contra_melhor["a"], contra_igual["a"])
        self.assertAlmostEqual(sum(contra_melhor.values()), 0)

    def test_sem_vencedor_ninguem_muda(self):
        self.assertEqual(ranking.variacoes({"a": 1000, "b": 1200}, None), {"a": 0, "b": 0})

    def test_k_dividido_entre_adversarios(self):
        delta = ranking.variacoes({"a": 1000, "b": 1000, "c": 1000}, "a")
        self.assertAlmostEqual(delta["a"], 16)
        self.assertAlmostEqual(delta["b"], -8)

    def test_ids_validos(self):
        self.assertTrue(ranking.id_valido("6F1C2A3B-0000-4000-8000-123456789ABC"))
        self.assertFalse(ranking.id_valido("curto"))
        self.assertFalse(ranking.id_valido("tem espaço no meio"))
        self.assertFalse(ranking.id_valido(None))


class TestRanking(unittest.TestCase):
    def setUp(self):
        self.r = ranking.Ranking()

    def test_registra_e_ordena(self):
        self.assertEqual(self.r.registrar_partida([(ANA, "Ana"), (BIA, "Bia")], ANA), {ANA: 16, BIA: -16})
        self.r.registrar_partida([(ANA, "Ana"), (CAIO, "Caio")], CAIO)
        top = self.r.top()
        self.assertEqual([j["nome"] for j in top], ["Caio", "Ana", "Bia"])
        # Ana (1016) perdeu para Caio (1000): perder para quem tem Elo menor custa mais que 16.
        self.assertEqual(top[1], {"posicao": 2, "nome": "Ana", "elo": 999, "partidas": 2, "vitorias": 1})
        self.assertEqual(self.r.jogador(BIA)["posicao"], 3)
        self.assertIsNone(self.r.jogador("id-ninguem-99"))

    def test_nome_mais_recente_e_ids_invalidos_ignorados(self):
        self.r.registrar_partida([(ANA, "Ana"), ("x", "Hacker"), (BIA, "Bia")], ANA)
        self.r.registrar_partida([(ANA, "Aninha"), (BIA, "Bia")], None)
        self.assertEqual([j["nome"] for j in self.r.top()], ["Aninha", "Bia"])
        self.assertEqual(self.r.jogador(ANA)["partidas"], 2)

    def test_sobrevive_em_arquivo(self):
        with tempfile.TemporaryDirectory() as pasta:
            caminho = os.path.join(pasta, "r.sqlite3")
            ranking.Ranking(caminho).registrar_partida([(ANA, "Ana"), (BIA, "Bia")], BIA)
            self.assertEqual(ranking.Ranking(caminho).jogador(BIA)["elo"], 1016)


class TestFimDePartida(unittest.TestCase):
    def jogar_ate_o_fim(self, servidor, sala):
        for _ in range(2000):
            if sala.encerrada:
                return
            p = sala.partida
            vez = p.jogador_atual
            # Rola até 2 tiros e para: a partida anda e termina com alguém vencendo.
            if p.turno["tiro"] >= 2 or p.turno["cerebro"] >= 4:
                servidor.agir(sala, vez, "parar")
            else:
                servidor.agir(sala, vez, "rolar")
        self.fail("a partida não terminou")

    def test_vitoria_atualiza_elo_uma_vez(self):
        r = ranking.Ranking()
        s = ServidorPartidas(rng=random.Random(5), ranking=r)
        sala = s.criar("Ana", ANA)
        s.entrar(sala.codigo, "Bia", BIA)
        s.entrar(sala.codigo, "Visitante")          # sem id: joga, mas fica fora do ranking
        self.jogar_ate_o_fim(s, sala)
        estado = sala.estado()
        self.assertEqual(estado["motivo_fim"], "vitoria")
        self.assertEqual(set(estado["elo"]), {"Ana", "Bia"})
        if estado["vencedor"] != "Visitante":
            self.assertEqual(sum(estado["elo"].values()), 0)
        self.assertEqual(sum(j["partidas"] for j in r.top()), 2)
        with self.assertRaises(ErroAcao):
            s.agir(sala, sala.partida.jogadores[0], "rolar")   # encerrada: nada é registrado de novo
        self.assertEqual(sum(j["partidas"] for j in r.top()), 2)

    def test_mesmo_id_nao_entra_duas_vezes(self):
        s = ServidorPartidas(ranking=ranking.Ranking())
        sala = s.criar("Ana", ANA)
        with self.assertRaisesRegex(ErroAcao, "já está nesta sala"):
            s.entrar(sala.codigo, "Ana 2", ANA)
        with self.assertRaisesRegex(ErroAcao, "jogador_id inválido"):
            s.entrar(sala.codigo, "Bia", "x")


class TestRotaRanking(unittest.TestCase):
    def test_get_ranking(self):
        async def cenario():
            r = ranking.Ranking()
            r.registrar_partida([(ANA, "Ana"), (BIA, "Bia")], ANA)
            servidor = ServidorHTTPWebSocket("127.0.0.1", 0, ServidorPartidas(ranking=r))
            srv = await servidor.iniciar()
            porta = srv.sockets[0].getsockname()[1]
            reader, writer = await asyncio.open_connection("127.0.0.1", porta)
            writer.write(("GET /ranking?limite=10&jogador=%s HTTP/1.1\r\nHost: x\r\n\r\n" % BIA).encode())
            await writer.drain()
            resposta = await reader.read()
            writer.close()
            await servidor.fechar()
            return resposta

        cabecalho, _, corpo = asyncio.run(cenario()).partition(b"\r\n\r\n")
        self.assertIn(b"200 OK", cabecalho)
        dados = json.loads(corpo)
        self.assertEqual([j["nome"] for j in dados["ranking"]], ["Ana", "Bia"])
        self.assertEqual(dados["voce"]["posicao"], 2)


class TestPagina(unittest.TestCase):
    def test_raiz_serve_a_mesa_web(self):
        async def cenario():
            servidor = ServidorHTTPWebSocket("127.0.0.1", 0, ServidorPartidas())
            srv = await servidor.iniciar()
            porta = srv.sockets[0].getsockname()[1]
            reader, writer = await asyncio.open_connection("127.0.0.1", porta)
            writer.write(b"GET / HTTP/1.1\r\nHost: x\r\n\r\n")
            await writer.drain()
            resposta = await reader.read()
            writer.close()
            await servidor.fechar()
            return resposta

        cabecalho, _, corpo = asyncio.run(cenario()).partition(b"\r\n\r\n")
        self.assertIn(b"200 OK", cabecalho)
        self.assertIn(b"text/html", cabecalho)
        self.assertIn(b"Zombie Dice", corpo)
        self.assertIn(b"jogador_id", corpo)


if __name__ == "__main__":
    unittest.main()
