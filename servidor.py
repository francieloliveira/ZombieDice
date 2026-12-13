"""Servidor HTTP e WebSocket autoritativo para partidas Zombie Dice.

Protocolo WebSocket: primeiro JSON {"acao":"criar|entrar", "nome":...,
"sala":..., "jogador_id":...}; em seguida {"acao":"rolar|parar"}. Cada resposta
inclui o estado completo e é enviada a todos os clientes da sala.

`jogador_id` é opcional: quem o envia entra no ranking global com Elo (ranking.py)
quando a partida termina. HTTP GET /ranking?limite=50&jogador=<id> devolve a tabela.
"""

import asyncio
import base64
import hashlib
import json
import os
import random
import secrets
import struct
from urllib.parse import parse_qs, urlparse

import jogo
import ranking as ranking_elo


class ErroAcao(ValueError):
    """Ação inválida, recusada sem alterar a partida."""


class MensagemGrande(ValueError):
    """Quadro WebSocket acima de TAMANHO_MAXIMO."""


# Opcodes WebSocket (RFC 6455, §5.2)
OP_CONTINUACAO, OP_TEXTO, OP_FECHAR, OP_PING, OP_PONG = 0x0, 0x1, 0x8, 0x9, 0xA
TAMANHO_MAXIMO = 65536
PAGINA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web", "index.html")


class Sala:
    def __init__(self, codigo, nome):
        self.codigo = codigo
        self.partida = None
        self.nomes = [nome]
        self.clientes = set()
        self.resultado = None
        self.jogadas = 0
        self.motivo_fim = None  # None, "vitoria" ou "todos_eliminados"
        self.ids = {}           # nome -> jogador_id, para o ranking
        self.variacao_elo = None  # {nome: variação} depois que a partida termina

    @property
    def encerrada(self):
        return self.motivo_fim is not None

    def recusar_se_encerrada(self):
        if self.motivo_fim == "vitoria":
            raise ErroAcao("partida encerrada: %s venceu" % self.partida.vencedor)
        if self.motivo_fim == "todos_eliminados":
            raise ErroAcao("partida encerrada: todos foram eliminados")

    def estado(self, erro=None):
        p = self.partida
        estado = {
            "sala": self.codigo,
            "jogadores": list(self.nomes),
            "iniciada": p is not None,
            "placar": p.placar_com_turno() if p else {
                nome: {"cerebro": 0, "passo": 0, "tiro": 0} for nome in self.nomes
            },
            "jogador_atual": p.jogador_atual if p else None,
            "turno": dict(p.turno) if p else {"cerebro": 0, "passo": 0, "tiro": 0},
            "vencedor": p.vencedor if p else None,
            "eliminados": list(p.eliminados) if p else [],
            "resultado": self.resultado,
            "encerrada": self.encerrada,
            "motivo_fim": self.motivo_fim,
            "elo": self.variacao_elo,
        }
        # O estado público contém apenas o necessário para desenhar a mesa.
        # O tubo, os dados pendentes e a semente pertencem ao servidor.
        if erro:
            estado["erro"] = erro
        return estado


class ServidorPartidas:
    def __init__(self, rng=random, ranking=None):
        self.salas = {}
        self.rng = rng
        self.ranking = ranking  # ranking_elo.Ranking, ou None para não registrar

    def criar(self, nome, jogador_id=None):
        nome = self._nome(nome)
        jogador_id = self._id(jogador_id)
        codigo = secrets.token_urlsafe(5).upper()
        while codigo in self.salas:
            codigo = secrets.token_urlsafe(5).upper()
        sala = Sala(codigo, nome)
        if jogador_id:
            sala.ids[nome] = jogador_id
        self.salas[codigo] = sala
        return sala

    def entrar(self, codigo, nome, jogador_id=None):
        sala = self.salas.get(str(codigo).upper())
        if not sala:
            raise ErroAcao("sala não encontrada")
        sala.recusar_se_encerrada()
        nome = self._nome(nome)
        if nome in sala.nomes:
            raise ErroAcao("nome já está nesta sala")
        if len(sala.nomes) >= 8:
            raise ErroAcao("sala cheia: máximo de 8 jogadores")
        jogador_id = self._id(jogador_id)
        if jogador_id and jogador_id in sala.ids.values():
            raise ErroAcao("este jogador já está nesta sala")
        sala.nomes.append(nome)
        if jogador_id:
            sala.ids[nome] = jogador_id
        if len(sala.nomes) >= 2:
            if sala.partida is None:
                sala.partida = jogo.Partida(sala.nomes, random=self.rng)
                sala.partida.iniciar_turno(sala.partida.proximo_jogador())
            elif sala.jogadas == 0:
                # Recalcula a vez inicial usando todos os nomes que entraram
                # antes da primeira ação, sem inspecionar detalhes de Partida.
                partida = jogo.Partida(sala.nomes, random=self.rng)
                sala.partida = partida
                partida.iniciar_turno(partida.proximo_jogador())
            else:
                sala.partida.jogadores.append(nome)
                sala.partida.placar[nome] = {"cerebro": 0, "passo": 0, "tiro": 0}
        return sala

    def agir(self, sala, nome, acao):
        p = sala.partida
        if not p:
            raise ErroAcao("a partida ainda não começou")
        sala.recusar_se_encerrada()
        if nome != p.jogador_atual:
            raise ErroAcao("ação recusada: não é a vez de %s" % p.jogador_atual)
        if acao == "rolar":
            lancamento = p.lancar()
            sala.jogadas += 1
            sala.resultado = {
                chave: lancamento[chave]
                for chave in ("jogador", "faces", "cores", "turno")
            }
            status = p.estado_do_jogador(nome)
            if status == jogo.STATUS_ELIMINADO:
                p.eliminar_jogador(nome)
                self._avancar(sala)
            elif status == jogo.STATUS_VITORIA:
                p.finalizar_vitoria(nome)
                sala.motivo_fim = "vitoria"
        elif acao == "parar":
            p.parar_turno(nome)
            sala.jogadas += 1
            sala.resultado = None
            self._avancar(sala)
        else:
            raise ErroAcao("ação desconhecida: use rolar ou parar")
        if sala.encerrada:
            self._registrar_fim(sala)
        return sala.estado()

    def _registrar_fim(self, sala):
        """Uma vez por partida: atualiza o Elo de quem jogou com jogador_id."""
        if sala.variacao_elo is not None or self.ranking is None:
            return
        participantes = [(sala.ids[n], n) for n in sala.nomes if n in sala.ids]
        vencedor = sala.ids.get(sala.partida.vencedor) if sala.partida.vencedor else None
        delta = self.ranking.registrar_partida(participantes, vencedor)
        sala.variacao_elo = {nome: delta[jid] for nome, jid in sala.ids.items() if jid in delta}

    @staticmethod
    def _avancar(sala):
        p = sala.partida
        if p.vencedor:
            return
        proximo = p.proximo_jogador()
        if proximo is None:
            p.jogados.clear()
            proximo = p.proximo_jogador()
        if proximo:
            p.iniciar_turno(proximo)
        else:
            # Ninguém pode mais jogar: a partida termina sem vencedor.
            sala.motivo_fim = "todos_eliminados"

    @staticmethod
    def _id(jogador_id):
        if jogador_id is None:
            return None
        if not ranking_elo.id_valido(jogador_id):
            raise ErroAcao("jogador_id inválido")
        return jogador_id

    @staticmethod
    def _nome(nome):
        if not isinstance(nome, str) or not nome.strip():
            raise ErroAcao("informe um nome de jogador")
        nome = nome.strip()
        if len(nome) > 40:
            raise ErroAcao("nome deve ter até 40 caracteres")
        return nome


class ServidorHTTPWebSocket:
    """Servidor asyncio mínimo, sem dependências de rede de terceiros."""
    def __init__(self, host="127.0.0.1", port=8765, gerenciador=None):
        self.host, self.port = host, port
        self.gerenciador = gerenciador or ServidorPartidas()
        self._server = None

    async def iniciar(self):
        self._server = await asyncio.start_server(self._cliente, self.host, self.port)
        return self._server

    async def fechar(self):
        if self._server:
            self._server.close()
            await self._server.wait_closed()

    async def _cliente(self, reader, writer):
        try:
            linha = await reader.readline()
            if not linha:
                return
            partes = linha.decode("ascii", "replace").split()
            headers = {}
            while True:
                linha = await reader.readline()
                if linha in (b"\r\n", b"\n", b""):
                    break
                chave, _, valor = linha.decode("latin1").partition(":")
                headers[chave.lower()] = valor.strip()
            if headers.get("upgrade", "").lower() == "websocket":
                await self._websocket(reader, writer, headers)
            elif len(partes) >= 2 and partes[0] == "GET" and urlparse(partes[1]).path == "/ranking":
                await self._resposta(writer, 200, self._ranking(partes[1]))
            elif len(partes) >= 2 and partes[0] == "GET" and urlparse(partes[1]).path in ("/", "/index.html"):
                await self._pagina(writer)
            elif len(partes) >= 2 and partes[1] == "/health":
                await self._resposta(writer, 200, {"status": "ok"})
            elif len(partes) >= 2 and partes[1] == "/rooms" and partes[0] == "POST":
                tamanho = min(int(headers.get("content-length", "0")), 4096)
                body = json.loads((await reader.readexactly(tamanho)).decode())
                sala = self.gerenciador.criar(body.get("nome"))
                await self._resposta(writer, 201, {"sala": sala.codigo, "estado": sala.estado()})
            else:
                await self._resposta(writer, 404, {"erro": "rota não encontrada"})
        except (ValueError, KeyError, json.JSONDecodeError) as exc:
            await self._resposta(writer, 400, {"erro": str(exc)})
        except (ConnectionError, asyncio.IncompleteReadError):
            pass
        finally:
            if not writer.is_closing():
                writer.close()
                try:
                    await writer.wait_closed()
                except ConnectionError:
                    pass

    def _ranking(self, alvo):
        tabela = self.gerenciador.ranking
        if tabela is None:
            return {"ranking": [], "voce": None}
        consulta = parse_qs(urlparse(alvo).query)
        try:
            limite = int(consulta.get("limite", ["50"])[0])
        except ValueError:
            limite = 50
        jogador = consulta.get("jogador", [None])[0]
        return {"ranking": tabela.top(limite), "voce": tabela.jogador(jogador) if jogador else None}

    async def _pagina(self, writer):
        """A mesa para jogar no navegador (web/index.html), no mesmo endereço do WebSocket."""
        try:
            with open(PAGINA, "rb") as arquivo:
                corpo = arquivo.read()
        except OSError:
            await self._resposta(writer, 404, {"erro": "página não encontrada"})
            return
        writer.write(("HTTP/1.1 200 OK\r\nContent-Type: text/html; charset=utf-8\r\n"
                      "Cache-Control: no-cache\r\nContent-Length: %d\r\nConnection: close\r\n\r\n"
                      % len(corpo)).encode() + corpo)
        await writer.drain()

    async def _resposta(self, writer, status, payload):
        corpo = json.dumps(payload, ensure_ascii=False).encode()
        frase = {200: "OK", 201: "Created", 400: "Bad Request", 404: "Not Found"}[status]
        writer.write(("HTTP/1.1 %d %s\r\nContent-Type: application/json; charset=utf-8\r\n"
                      "Content-Length: %d\r\nConnection: close\r\n\r\n" %
                      (status, frase, len(corpo))).encode() + corpo)
        await writer.drain()

    async def _websocket(self, reader, writer, headers):
        chave = headers.get("sec-websocket-key")
        if not chave:
            return
        aceita = base64.b64encode(hashlib.sha1(
            (chave + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()).decode()
        writer.write(("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n"
                      "Connection: Upgrade\r\nSec-WebSocket-Accept: %s\r\n\r\n" % aceita).encode())
        await writer.drain()
        sala = nome = None
        try:
            while True:
                try:
                    opcode, dados_frame = await self._ler_frame(reader)
                except MensagemGrande:
                    await self._fechar_ws(writer, 1009, "mensagem muito grande")
                    return
                if opcode == OP_FECHAR:
                    await self._fechar_ws(writer, 1000)
                    return
                if opcode == OP_PING:
                    await self._quadro(writer, OP_PONG, dados_frame)
                    continue
                if opcode == OP_PONG:
                    continue
                if opcode != OP_TEXTO:
                    # Binário, continuação (mensagem fragmentada) ou opcode desconhecido.
                    await self._fechar_ws(writer, 1003, "só mensagens de texto JSON")
                    return
                try:
                    try:
                        dados = json.loads(dados_frame.decode("utf-8"))
                    except (UnicodeDecodeError, json.JSONDecodeError):
                        raise ErroAcao("mensagem não é JSON válido")
                    if not isinstance(dados, dict):
                        raise ErroAcao("mensagem deve ser um objeto JSON")
                    acao = dados.get("acao")
                    if sala is None:
                        if acao == "criar":
                            sala = self.gerenciador.criar(dados.get("nome"), dados.get("jogador_id"))
                            nome = sala.nomes[0]
                        elif acao == "entrar":
                            sala = self.gerenciador.entrar(dados.get("sala"), dados.get("nome"),
                                                           dados.get("jogador_id"))
                            nome = sala.nomes[-1]
                        else:
                            raise ErroAcao("primeira ação deve ser criar ou entrar")
                        sala.clientes.add(writer)
                        await self._broadcast(sala)
                    else:
                        self.gerenciador.agir(sala, nome, acao)
                        await self._broadcast(sala)
                except (ErroAcao, ValueError, TypeError) as exc:
                    await self._enviar(writer, {"erro": str(exc), "estado": sala.estado() if sala else None})
        except (ConnectionError, asyncio.IncompleteReadError):
            pass
        finally:
            if sala:
                sala.clientes.discard(writer)

    async def _broadcast(self, sala):
        payload = sala.estado()
        await asyncio.gather(*(self._enviar(c, payload) for c in tuple(sala.clientes)), return_exceptions=True)

    async def _enviar(self, writer, payload):
        dados = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()
        await self._quadro(writer, OP_TEXTO, dados)

    async def _quadro(self, writer, opcode, dados=b""):
        """Envia um quadro final (FIN) sem máscara, como manda a RFC 6455 para o servidor."""
        tamanho = len(dados)
        if tamanho < 126:
            cabecalho = bytes((0x80 | opcode, tamanho))
        elif tamanho < 65536:
            cabecalho = bytes((0x80 | opcode, 126)) + struct.pack("!H", tamanho)
        else:
            cabecalho = bytes((0x80 | opcode, 127)) + struct.pack("!Q", tamanho)
        writer.write(cabecalho + dados)
        await writer.drain()

    async def _fechar_ws(self, writer, codigo, motivo=""):
        try:
            await self._quadro(writer, OP_FECHAR, struct.pack("!H", codigo) + motivo.encode()[:120])
        except ConnectionError:
            pass

    async def _ler_frame(self, reader):
        """Lê um quadro e devolve (opcode, dados). Mensagem fragmentada vira OP_CONTINUACAO."""
        cab = await reader.readexactly(2)
        fin, opcode, tamanho = cab[0] & 0x80, cab[0] & 0x0F, cab[1] & 0x7F
        if tamanho == 126:
            tamanho = struct.unpack("!H", await reader.readexactly(2))[0]
        elif tamanho == 127:
            tamanho = struct.unpack("!Q", await reader.readexactly(8))[0]
        if tamanho > TAMANHO_MAXIMO:
            raise MensagemGrande()
        mascara = await reader.readexactly(4) if cab[1] & 0x80 else None
        dados = await reader.readexactly(tamanho)
        if mascara:
            dados = bytes(byte ^ mascara[i % 4] for i, byte in enumerate(dados))
        if not fin:
            return OP_CONTINUACAO, dados  # fragmentação não é suportada
        return opcode, dados


async def servir(host="127.0.0.1", port=8765, caminho_ranking="ranking.sqlite3"):
    gerenciador = ServidorPartidas(ranking=ranking_elo.Ranking(caminho_ranking))
    servidor = ServidorHTTPWebSocket(host, port, gerenciador)
    await servidor.iniciar()
    async with servidor._server:
        await servidor._server.serve_forever()


if __name__ == "__main__":
    # No container, ZD_HOST=0.0.0.0; fora dele o padrão continua só local.
    # ZD_RANKING: arquivo SQLite do ranking; no container fica no volume /data.
    asyncio.run(servir(os.environ.get("ZD_HOST", "127.0.0.1"),
                       int(os.environ.get("ZD_PORT", "8765")),
                       os.environ.get("ZD_RANKING", "ranking.sqlite3")))
