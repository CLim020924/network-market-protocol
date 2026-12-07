# 학습 4묶음: TCP 연결과 ID 등록. 상품·채팅의 pass는 이후 학습할 자리다.
"""상품·문의방·실시간 채팅의 요청과 응답. UI는 ui.py에 둔다."""
from socket import socket, AF_INET, SOCK_STREAM, SHUT_RDWR, timeout
from threading import Thread, Lock, Event
from queue import Queue
import argparse

HOST = '127.0.0.1'
PORT = 5070
MAX_LINE = 4096


# 1. Client: 한 사용자의 TCP 연결·ID·공통 목록 수신과 응답 분류.
class Client:
    def __init__(self, host=HOST, port=PORT, echo=False):
        self.host, self.port, self.echo = host, port, echo
        self.connection_socket = None
        self.receive_buffer = b''
        self.send_lock = Lock()
        self.stop_event = Event()
        self.registration_done = Event()
        self.registration_error = None
        self.user_id, self.name = None, ''
        self.events = Queue()
        self.response_groups = {}

    def connect(self, name):
        """소켓 연결 → ID 등록. 발급된 사용자 번호(int)를 반환한다."""
        try:
            self.connection_socket = socket(AF_INET, SOCK_STREAM)
            self.connection_socket.settimeout(3)
            self.connection_socket.connect((self.host, self.port))
            self.connection_socket.settimeout(1)
            Thread(target=self.listen_for_messages, daemon=True).start()
            self.send('ID', name.strip())
            if not self.registration_done.wait(5) or self.user_id is None:
                raise ValueError(self.registration_error or 'CONNECTION_CLOSED')
            return self.user_id
        except (OSError, ValueError):
            self.close()
            raise

    def send(self, command, *fields):
        """필드를 콜론으로 이어 한 줄로 전송한다. 반환값은 None."""
        text_fields = list(map(str, (command, *fields)))
        if any(any(char in field for char in ':\r\n') for field in text_fields):
            raise ValueError('BAD_VALUE')
        line = ':'.join(text_fields)
        packet = (line + '\n').encode('utf-8')
        if len(packet) - 1 > MAX_LINE:
            raise ValueError('MESSAGE_TOO_LONG')
        if self.stop_event.is_set() or self.connection_socket is None:
            raise OSError('CONNECTION_CLOSED')
        with self.send_lock:
            self.connection_socket.sendall(packet)
        self.emit('wire', direction='send', text=line)

    def receive_into_buffer(self):
        while not self.stop_event.is_set():
            try:
                received_data = self.connection_socket.recv(65536)
                if not received_data:
                    raise ConnectionError('CONNECTION_CLOSED')
                self.receive_buffer += received_data
                return
            except timeout:
                continue
        raise ConnectionError('CONNECTION_CLOSED')

    def receive_line(self):
        while b'\n' not in self.receive_buffer:
            if len(self.receive_buffer) > MAX_LINE:
                raise ValueError('BAD_FRAME')
            self.receive_into_buffer()
        raw_line, self.receive_buffer = self.receive_buffer.split(b'\n', 1)
        if len(raw_line) > MAX_LINE or b'\r' in raw_line:
            raise ValueError('BAD_FRAME')
        return raw_line.decode('utf-8')

    def listen_for_messages(self):
        try:
            while not self.stop_event.is_set():
                line = self.receive_line()
                self.emit('wire', direction='receive', text=line)
                self.handle_message(line.split(':'))
        except (OSError, ValueError, IndexError, KeyError) as error:
            if not self.stop_event.is_set():
                self.emit('error', command='CONNECTION', reason=str(error))
        finally:
            self.stop_event.set()
            self.registration_done.set()
            if self.connection_socket is not None:
                self.connection_socket.close()
            self.emit('closed')

    def close(self):
        if self.connection_socket is None or self.stop_event.is_set():
            return
        self.stop_event.set()
        try:
            self.connection_socket.shutdown(SHUT_RDWR)
        except OSError:
            pass
        self.connection_socket.close()

    def emit(self, event_kind, **data):
        self.events.put({'type': event_kind, **data})
        if self.echo and event_kind == 'wire' and data['direction'] == 'receive':
            print('\n[받음]', data['text'], flush=True)

    def handle_list(self, fields):
        pass

    def handle_message(self, fields):
        marker = fields[0]
        key = fields[1] if marker in ('BEGIN', 'END', 'Success', 'Fail', 'NOTICE') else marker
        if key == 'ID':
            if marker == 'Fail':
                self.registration_error = fields[-1]
            else:
                _, _, user_id, self.name = fields
                self.user_id = int(user_id)
                self.emit('user', id=self.user_id, name=self.name)
            self.registration_done.set()
            result = {}
        elif marker == 'NOTICE':
            self.emit('notice', entity=key, id=int(fields[2]))
            return
        else:
            feature = self.response_groups.get(key)
            if feature is None:
                if marker != 'Fail':
                    raise ValueError('UNKNOWN_RESPONSE')
                result = {}
            else:
                result = feature.handle_response(fields)
        if marker == 'Success':
            self.emit('success', command=key, **result)
        elif marker == 'Fail':
            self.emit('error', command=key, reason=fields[-1])


# 2. 상품: 상품 요청과 응답 해석.
class ProductClient:
    def __init__(self, client):
        pass

    def create_item(self, title, price, description):
        pass

    def edit_item(self, item_id, title, price, description):
        pass

    def list_items(self, keyword=''):
        pass

    def detail(self, item_id):
        pass

    def handle_response(self, fields):
        pass

    def handle_item(self, fields):
        pass


# 3. 채팅: 문의방 요청과 실시간 메시지 해석.
class ChatClient:
    def __init__(self, client):
        pass

    def open_room(self, item_id):
        pass

    def list_rooms(self):
        pass


    def chat(self, room_id, message_text):
        pass

    def handle_response(self, fields):
        pass

    def handle_chat(self, fields):
        pass


# 4. 학습 실행: 현재는 접속과 ID 등록까지만 실행한다.
def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--id', help='시연용 사용자 이름. 생략하면 터미널에서 입력한다.')
    parser.add_argument('--port', type=int, default=PORT)
    arguments = parser.parse_args()
    client = Client(port=arguments.port, echo=True)
    try:
        name = arguments.id
        if name is None:
            name = input('사용자 이름: ')
        user_id = client.connect(name)
        print(f'접속 완료: {client.name} / 사용자 ID {user_id}', flush=True)
        input('Enter를 누르면 이 클라이언트만 종료합니다. ')
    except (OSError, ValueError) as error:
        print('종료:', error, flush=True)
    except (KeyboardInterrupt, EOFError):
        pass
    finally:
        client.close()


if __name__ == '__main__':
    main()
