"""상품·문의방·실시간 채팅의 요청과 응답. UI는 ui.py에 둔다."""
from socket import socket, AF_INET, SOCK_STREAM, SHUT_RDWR, timeout
from threading import Thread, Lock, Event
from queue import Queue
from pathlib import Path
import argparse

HOST = '127.0.0.1'
PORT = 5070
MAX_LINE = 4096
MAX_PHOTO = 1024 * 1024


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
        self.events = Queue()          # 수신 스레드가 UI로 전달하는 결과.
        self.list_buffers = {}         # ITEMS/ROOMS -> 수신 중인 개수와 행.
        self.products = ProductClient(self)
        self.chats = ChatClient(self)
        self.response_groups = {
            'SELL': self.products, 'EDIT': self.products, 'LIST': self.products,
            'SEARCH': self.products, 'DETAIL': self.products, 'ITEM': self.products, 'ITEMS': self.products,
            'PHOTO': self.products,
            'CHAT': self.chats, 'ROOM': self.chats, 'ROOMS': self.chats, 'MESSAGE': self.chats,
        }

    def connect(self, name):
        """소켓 연결 → ID 등록 → 첫 목록 요청. 발급된 사용자 번호(int)를 반환한다."""
        try:
            self.connection_socket = socket(AF_INET, SOCK_STREAM)
            self.connection_socket.settimeout(3)
            self.connection_socket.connect((self.host, self.port))
            self.connection_socket.settimeout(1)
            Thread(target=self.listen_for_messages, daemon=True).start()
            self.send('ID', name.strip())
            if not self.registration_done.wait(5) or self.user_id is None:
                raise ValueError(self.registration_error or 'CONNECTION_CLOSED')
            self.products.list_items()
            self.chats.list_rooms()
            return self.user_id
        except (OSError, ValueError):
            self.close()
            raise

    def send(self, command, *fields, body=b''):
        """텍스트 헤더와 선택적 사진 본문을 함께 전송한다. 반환값은 None."""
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
            self.connection_socket.sendall(packet + body)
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

    def receive_bytes(self, byte_count):
        """사진 본문을 정확히 byte_count바이트 반환하고 나머지는 버퍼에 남긴다."""
        while len(self.receive_buffer) < byte_count:
            self.receive_into_buffer()
        body, self.receive_buffer = self.receive_buffer[:byte_count], self.receive_buffer[byte_count:]
        return body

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
        """ITEMS/ROOMS의 BEGIN~END 공통 처리. END에서 완성된 행 dict를 반환한다."""
        kind = fields[1]
        if fields[0] == 'BEGIN':
            count = int(fields[-1])
            if kind in self.list_buffers or count < 0:
                raise ValueError('BAD_FRAME')
            self.list_buffers[kind] = {'count': count, 'rows': {}}
            return None
        batch = self.list_buffers.pop(kind, None)
        if batch is None or len(batch['rows']) != batch['count']:
            raise ValueError('BAD_COUNT')
        return batch['rows']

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
        self.client = client
        self.items = {}

    def read_photo(self, path):
        """선택한 파일의 바이트를 반환한다. 1 MiB를 넘는 내용은 보내지 않는다."""
        with Path(path).open('rb') as file:
            data = file.read(MAX_PHOTO + 1)
        if not data or len(data) > MAX_PHOTO:
            raise ValueError('PHOTO_SIZE')
        return data

    def create_item(self, title, price, description, photo=b''):
        if len(photo) > MAX_PHOTO:
            raise ValueError('PHOTO_SIZE')
        self.client.send('SELL', title, price, description, len(photo), body=photo)

    def edit_item(self, item_id, title, price, description):
        self.client.send('EDIT', item_id, title, price, description)

    def list_items(self, keyword=''):
        if keyword:
            self.client.send('SEARCH', keyword)
        else:
            self.client.send('LIST')

    def detail(self, item_id):
        self.client.send('DETAIL', item_id)
        self.client.send('PHOTO', item_id)

    def handle_response(self, fields):
        if fields[0] in ('BEGIN', 'END'):
            rows = self.client.handle_list(fields)
            if rows is not None:
                self.items = rows
                self.client.emit('items', values=list(rows.values()))
        elif fields[0] == 'PHOTO':
            _, item_id, byte_count = fields
            byte_count = int(byte_count)
            if not 0 <= byte_count <= MAX_PHOTO:
                raise ValueError('BAD_FRAME')
            photo = self.client.receive_bytes(byte_count)
            self.client.emit('photo', item_id=int(item_id), data=photo)
        elif fields[0] == 'ITEM':
            self.handle_item(fields)
        elif fields[0] == 'Success':
            return {'item_id': int(fields[2])}
        return {}

    def handle_item(self, fields):
        _, item_id, seller_id, seller_name, title, price, description = fields
        item = {
            'id': int(item_id), 'seller_id': int(seller_id), 'seller_name': seller_name,
            'title': title, 'price': int(price), 'description': description,
        }
        batch = self.client.list_buffers.get('ITEMS')
        if batch is not None:
            batch['rows'][item['id']] = item
        else:
            self.items[item['id']] = item
            self.client.emit('item', item=item)


# 3. 채팅: 문의방 요청과 실시간 메시지 해석.
class ChatClient:
    def __init__(self, client):
        self.client = client
        self.rooms = {}

    def open_room(self, item_id):
        self.client.send('ROOM', item_id)

    def list_rooms(self):
        self.client.send('ROOMS')


    def chat(self, room_id, message_text):
        self.client.send('CHAT', room_id, message_text)

    def handle_response(self, fields):
        if fields[0] in ('BEGIN', 'END'):
            rows = self.client.handle_list(fields)
            if rows is not None:
                self.rooms = rows
                self.client.emit('rooms', values=list(rows.values()))
        elif fields[0] in ('ROOM', 'MESSAGE'):
            self.handle_chat(fields)
        elif fields[0] == 'Success':
            if fields[1] == 'ROOM':
                return {'room_id': int(fields[2]), 'item_id': int(fields[3])}
            return {'room_id': int(fields[2]), 'seq': int(fields[3])}
        return {}

    def handle_chat(self, fields):
        if fields[0] == 'ROOM':
            _, room_id, item_id, seller_id, seller_name, buyer_id, buyer_name, title, price = fields
            room = {
                'id': int(room_id), 'item_id': int(item_id),
                'seller_id': int(seller_id), 'seller_name': seller_name,
                'buyer_id': int(buyer_id), 'buyer_name': buyer_name,
                'title': title, 'price': int(price),
            }
            batch = self.client.list_buffers.get('ROOMS')
            if batch is None:
                raise ValueError('BAD_FRAME')
            batch['rows'][room['id']] = room
        else:
            _, room_id_text, sequence_text, sender_id, sender_name, message_text = fields
            room_id = int(room_id_text)
            sequence = int(sequence_text)
            message = {'seq': sequence, 'sender_id': int(sender_id),
                       'sender_name': sender_name, 'text': message_text}
            self.client.emit('message', room_id=room_id, message=message)


# 4. 실행: 기본은 UI, --console은 텍스트 명령 입력.
def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--id', help='시연용 사용자 이름. 생략하면 터미널에서 입력한다.')
    parser.add_argument('--port', type=int, default=PORT)
    parser.add_argument('--console', action='store_true')
    arguments = parser.parse_args()
    client = Client(port=arguments.port, echo=arguments.console)
    try:
        name = arguments.id
        if name is None:
            name = input('사용자 이름: ')
        user_id = client.connect(name)
        print(f'접속 완료: {client.name} / 사용자 ID {user_id}', flush=True)
        if arguments.console:
            while not client.stop_event.is_set():
                line = input('명령> ').strip()
                if line:
                    client.send(*line.split(':'))
        else:
            from ui import run
            run(client)
    except (OSError, ValueError) as error:
        print('종료:', error, flush=True)
    except (KeyboardInterrupt, EOFError):
        pass
    finally:
        client.close()


if __name__ == '__main__':
    main()
