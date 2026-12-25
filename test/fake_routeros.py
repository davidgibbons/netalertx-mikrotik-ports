"""Serve one switch from a JSON file over the RouterOS API: fake_routeros.py FILE PORT [CERT KEY]"""

import json
import socketserver
import ssl
import sys


def encode(word):
    data = word.encode()
    size = len(data)
    return (bytes([size]) if size < 0x80 else (size | 0x8000).to_bytes(2, 'big')) + data


class Handler(socketserver.StreamRequestHandler):
    def sentence(self):
        words = []
        while size := self.rfile.read(1):
            length = size[0]
            if length >= 0x80:
                length = (length & 0x3f) << 8 | self.rfile.read(1)[0]
            if not length:
                return words
            words.append(self.rfile.read(length).decode())
        return None

    def reply(self, *words):
        self.wfile.write(b''.join(map(encode, words)) + b'\0')

    def handle(self):
        authenticated = False
        while words := self.sentence():
            command = words[0]
            if command == '/login':
                authenticated = {'=name=netalertx', '=password=secret'} <= set(words)
            if not authenticated:
                self.reply('!trap', '=message=invalid user name or password (6)')
            elif command.endswith('/print'):
                for row in DATA.get(command.removesuffix('/print'), []):
                    self.reply('!re', *(f'={key}={value}' for key, value in row.items()))
            self.reply('!done')


class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


with open(sys.argv[1]) as file:
    DATA = json.load(file)
server = Server(('0.0.0.0', int(sys.argv[2])), Handler)
if len(sys.argv) > 3:
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(sys.argv[3], sys.argv[4])
    server.socket = context.wrap_socket(server.socket, server_side=True)
server.serve_forever()
