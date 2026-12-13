"""Testes das ações autoritativas do servidor, sem navegador."""

import os
import asyncio
import base64
import hashlib
import json
import random
import struct
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from servidor import ErroAcao, ServidorHTTPWebSocket, ServidorPartidas


class TestServidorPartidas(unittest.TestCase):
    def setUp(self):
        self.servidor = ServidorPartidas(rng=random.Random(23))
        self.sala = self.servidor.criar("Ana")
        self.servidor.entrar(self.sala.codigo, "Beto")
        self.servidor.entrar(self.sala.codigo, "Caio")

    def test_estado_completo_tem_tres_jogadores_e_placar(self):
        estado = self.sala.estado()
        self.assertEqual(estado["jogadores"], ["Ana", "Beto", "Caio"])
        self.assertIn(estado["jogador_atual"], estado["jogadores"])
        self.assertEqual(set(estado["placar"]), set(estado["jogadores"]))
        self.assertNotIn("copo", estado)
        self.assertNotIn("rng", estado)
        self.assertNotIn("dados_passo", estado)

    def test_jogador_fora_da_vez_e_recusado_sem_mudar_estado(self):
        atual = self.sala.partida.jogador_atual
        outro = next(nome for nome in self.sala.nomes if nome != atual)
        antes = self.sala.estado()
        with self.assertRaisesRegex(ErroAcao, "não é a vez"):
            self.servidor.agir(self.sala, outro, "rolar")
        self.assertEqual(self.sala.estado(), antes)

    def test_acao_valida_atualiza_estado_serializavel(self):
        atual = self.sala.partida.jogador_atual
        estado = self.servidor.agir(self.sala, atual, "rolar")
        self.assertEqual(estado["resultado"]["jogador"], atual)
        self.assertEqual(len(estado["resultado"]["faces"]), 3)
        self.assertEqual(len(estado["resultado"]["cores"]), 3)
        self.assertEqual(len(estado["placar"]), 3)


class SempreRandom(object):
    """Tira sempre o primeiro dado do tubo e sempre a mesma face.

    choice também escolhe o próximo jogador: para listas de nomes, o primeiro.
    """

    def __init__(self, face):
        self.face = face

    def randrange(self, n):
        return 0

    def choice(self, seq):
        return self.face if self.face in seq else seq[0]


class TestServidorFimDePartida(unittest.TestCase):
    def nova_sala(self, face):
        servidor = ServidorPartidas(rng=SempreRandom(face))
        sala = servidor.criar("Ana")
        servidor.entrar(sala.codigo, "Beto")
        return servidor, sala

    def test_parar_passa_a_vez(self):
        servidor, sala = self.nova_sala("P")
        primeiro = sala.partida.jogador_atual
        servidor.agir(sala, primeiro, "rolar")
        estado = servidor.agir(sala, primeiro, "parar")
        self.assertNotEqual(estado["jogador_atual"], primeiro)
        self.assertFalse(estado["encerrada"])

    def test_todos_eliminados_encerram_a_partida(self):
        servidor, sala = self.nova_sala("T")
        primeiro = sala.partida.jogador_atual
        estado = servidor.agir(sala, primeiro, "rolar")  # 3 tiros: eliminado
        self.assertEqual(estado["eliminados"], [primeiro])
        self.assertFalse(estado["encerrada"])
        segundo = estado["jogador_atual"]
        estado = servidor.agir(sala, segundo, "rolar")
        self.assertTrue(estado["encerrada"])
        self.assertEqual(estado["motivo_fim"], "todos_eliminados")
        self.assertIsNone(estado["vencedor"])
        self.assertIsNone(estado["jogador_atual"])
        self.assertEqual(sorted(estado["eliminados"]), ["Ana", "Beto"])

    def test_acao_depois_de_todos_eliminados_tem_erro_claro(self):
        servidor, sala = self.nova_sala("T")
        servidor.agir(sala, sala.partida.jogador_atual, "rolar")
        servidor.agir(sala, sala.partida.jogador_atual, "rolar")
        antes = sala.estado()
        with self.assertRaisesRegex(ErroAcao, "partida encerrada: todos foram eliminados"):
            servidor.agir(sala, "Ana", "rolar")
        self.assertEqual(sala.estado(), antes)

    def test_vitoria_encerra_e_recusa_acoes_e_entradas(self):
        servidor, sala = self.nova_sala("C")
        vencedor = sala.partida.jogador_atual
        for _ in range(5):  # 3 cérebros por rolagem: 15 >= 13
            estado = servidor.agir(sala, vencedor, "rolar")
            if estado["encerrada"]:
                break
        self.assertEqual(estado["motivo_fim"], "vitoria")
        self.assertEqual(estado["vencedor"], vencedor)
        for nome in ("Ana", "Beto"):
            with self.assertRaisesRegex(ErroAcao, "partida encerrada: %s venceu" % vencedor):
                servidor.agir(sala, nome, "rolar")
        with self.assertRaisesRegex(ErroAcao, "partida encerrada"):
            servidor.entrar(sala.codigo, "Caio")
        self.assertEqual(sala.nomes, ["Ana", "Beto"])


class TestServidorWebSocket(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.app = ServidorHTTPWebSocket(port=0, gerenciador=ServidorPartidas(rng=random.Random(23)))
        self.server = await self.app.iniciar()
        self.port = self.server.sockets[0].getsockname()[1]
        self.clientes = []

    async def asyncTearDown(self):
        for reader, writer in self.clientes:
            writer.close()
            try:
                await writer.wait_closed()
            except ConnectionError:
                pass
        await self.app.fechar()

    async def conectar(self):
        reader, writer = await asyncio.open_connection("127.0.0.1", self.port)
        chave = base64.b64encode(os.urandom(16)).decode()
        writer.write(("GET / HTTP/1.1\r\nHost: localhost\r\nUpgrade: websocket\r\n"
                      "Connection: Upgrade\r\nSec-WebSocket-Version: 13\r\n"
                      "Sec-WebSocket-Key: %s\r\n\r\n" % chave).encode())
        await writer.drain()
        resposta = await reader.readuntil(b"\r\n\r\n")
        self.assertIn(b"101 Switching Protocols", resposta)
        esperado = base64.b64encode(hashlib.sha1(
            (chave + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest())
        self.assertIn(esperado, resposta)
        self.clientes.append((reader, writer))
        return reader, writer

    async def enviar(self, writer, payload):
        dados = json.dumps(payload).encode()
        mascara = os.urandom(4)
        if len(dados) < 126:
            cab = bytes((0x81, 0x80 | len(dados)))
        else:
            cab = bytes((0x81, 0x80 | 126)) + struct.pack("!H", len(dados))
        writer.write(cab + mascara + bytes(b ^ mascara[i % 4] for i, b in enumerate(dados)))
        await writer.drain()

    async def receber(self, reader):
        cab = await asyncio.wait_for(reader.readexactly(2), 2)
        tamanho = cab[1] & 0x7f
        if tamanho == 126:
            tamanho = struct.unpack("!H", await reader.readexactly(2))[0]
        dados = await asyncio.wait_for(reader.readexactly(tamanho), 2)
        return json.loads(dados)

    async def quadro(self, writer, primeiro_byte, dados=b""):
        """Envia um quadro cru, mascarado como faz um cliente."""
        mascara = os.urandom(4)
        if len(dados) < 126:
            cab = bytes((primeiro_byte, 0x80 | len(dados)))
        elif len(dados) < 65536:
            cab = bytes((primeiro_byte, 0x80 | 126)) + struct.pack("!H", len(dados))
        else:
            cab = bytes((primeiro_byte, 0x80 | 127)) + struct.pack("!Q", len(dados))
        writer.write(cab + mascara + bytes(b ^ mascara[i % 4] for i, b in enumerate(dados)))
        await writer.drain()

    async def receber_quadro(self, reader):
        """Devolve (opcode, dados) do próximo quadro do servidor."""
        cab = await asyncio.wait_for(reader.readexactly(2), 2)
        tamanho = cab[1] & 0x7f
        if tamanho == 126:
            tamanho = struct.unpack("!H", await reader.readexactly(2))[0]
        dados = await asyncio.wait_for(reader.readexactly(tamanho), 2)
        return cab[0] & 0x0f, dados

    async def assert_fechou(self, reader, codigo):
        opcode, dados = await self.receber_quadro(reader)
        self.assertEqual(opcode, 0x8)
        self.assertEqual(struct.unpack("!H", dados[:2])[0], codigo)
        try:
            self.assertEqual(await asyncio.wait_for(reader.read(), 2), b"")
        except ConnectionResetError:
            pass  # o servidor fechou com dados do cliente ainda não lidos: o TCP manda RST

    async def test_ping_recebe_pong_com_os_mesmos_dados(self):
        reader, writer = await self.conectar()
        await self.quadro(writer, 0x89, b"oi")
        self.assertEqual(await self.receber_quadro(reader), (0xA, b"oi"))

    async def test_pong_e_ignorado_e_a_conexao_continua(self):
        reader, writer = await self.conectar()
        await self.quadro(writer, 0x8A, b"x")
        await self.enviar(writer, {"acao": "criar", "nome": "Ana"})
        self.assertEqual((await self.receber(reader))["jogadores"], ["Ana"])

    async def test_quadro_binario_fecha_com_1003(self):
        reader, writer = await self.conectar()
        await self.quadro(writer, 0x82, b"{}")
        await self.assert_fechou(reader, 1003)

    async def test_mensagem_fragmentada_fecha_com_1003(self):
        reader, writer = await self.conectar()
        await self.quadro(writer, 0x01, b'{"acao":')  # texto sem FIN
        await self.assert_fechou(reader, 1003)

    async def test_mensagem_grande_fecha_com_1009(self):
        reader, writer = await self.conectar()
        await self.quadro(writer, 0x81, b" " * 70000)
        await self.assert_fechou(reader, 1009)

    async def test_fechamento_do_cliente_recebe_fechamento(self):
        reader, writer = await self.conectar()
        await self.quadro(writer, 0x88, struct.pack("!H", 1000))
        await self.assert_fechou(reader, 1000)

    async def test_json_que_nao_e_objeto_recebe_erro_e_conexao_continua(self):
        reader, writer = await self.conectar()
        for cru, erro in ((b"[]", "objeto JSON"), (b'"x"', "objeto JSON"), (b"{", "JSON válido")):
            await self.quadro(writer, 0x81, cru)
            resposta = await self.receber(reader)
            self.assertIn(erro, resposta["erro"])
        await self.enviar(writer, {"acao": "criar", "nome": "Ana"})
        self.assertEqual((await self.receber(reader))["jogadores"], ["Ana"])

    async def test_tres_jogadores_recebem_estado_comum_e_recusa_pela_rede(self):
        r1, w1 = await self.conectar()
        await self.enviar(w1, {"acao": "criar", "nome": "Ana"})
        estado = await self.receber(r1)
        codigo = estado["sala"]

        r2, w2 = await self.conectar()
        await self.enviar(w2, {"acao": "entrar", "sala": codigo, "nome": "Beto"})
        await self.receber(r1)
        await self.receber(r2)

        r3, w3 = await self.conectar()
        await self.enviar(w3, {"acao": "entrar", "sala": codigo, "nome": "Caio"})
        estados = [await self.receber(r) for r in (r1, r2, r3)]
        self.assertEqual([e["jogadores"] for e in estados], [["Ana", "Beto", "Caio"]] * 3)
        atual = estados[0]["jogador_atual"]
        por_nome = {"Ana": (r1, w1), "Beto": (r2, w2), "Caio": (r3, w3)}

        await self.enviar(por_nome[atual][1], {"acao": "rolar"})
        apos_rolar = [await self.receber(r) for r in (r1, r2, r3)]
        self.assertEqual(apos_rolar[0], apos_rolar[1])
        self.assertEqual(apos_rolar[1], apos_rolar[2])
        self.assertEqual(len(apos_rolar[0]["resultado"]["faces"]), 3)

        fora = next(nome for nome in por_nome if nome != apos_rolar[0]["jogador_atual"])
        await self.enviar(por_nome[fora][1], {"acao": "parar"})
        resposta = await self.receber(por_nome[fora][0])
        self.assertIn("não é a vez", resposta["erro"])
        self.assertEqual(resposta["estado"], apos_rolar[0])


if __name__ == "__main__":
    unittest.main()
