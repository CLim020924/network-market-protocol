"""상품 등록·조회와 상품별 1대1 문의방·실시간 채팅을 제공하는 TCP 서버."""
from socket import socket, AF_INET, SOCK_STREAM, SOL_SOCKET, SO_REUSEADDR, SHUT_RDWR, timeout
from threading import Thread, Lock, Event
from io import BytesIO
from PIL import Image
import argparse

HOST = '127.0.0.1'
PORT = 5070
MAX_LINE = 4096                 # LF를 제외한 UTF-8 메시지의 최대 바이트 수.
MAX_PHOTO = 1024 * 1024         # 상품 사진 한 장, 최대 1 MiB.


# 1. 연결: 클라이언트별 소켓·수신 버퍼·송신 잠금.
class ClientConnection:
    def __init__(self, connection_socket):
        self.connection_socket = connection_socket
        self.user_id = None
        self.receive_buffer = b''
        self.send_lock = Lock()
        self.closed_event = Event()
        connection_socket.settimeout(1)

    def receive_into_buffer(self):
        """받은 바이트를 이 연결의 버퍼에 누적한다. 반환값은 None."""
        while not self.closed_event.is_set():
            try:
                received_data = self.connection_socket.recv(65536)
                if not received_data:
                    raise ConnectionError('상대 연결 종료')
                self.receive_buffer += received_data
                return
            except timeout:
                continue
        raise ConnectionError('서버 종료')

    def receive_line(self):
        """LF까지 한 메시지를 꺼내 문자열로 반환한다. 나머지는 버퍼에 남긴다."""
        while b'\n' not in self.receive_buffer:
            if len(self.receive_buffer) > MAX_LINE:
                raise ValueError('BAD_FRAME')
            self.receive_into_buffer()
        raw_line, self.receive_buffer = self.receive_buffer.split(b'\n', 1)
        if len(raw_line) > MAX_LINE or b'\r' in raw_line:
            raise ValueError('BAD_FRAME')
        return raw_line.decode('utf-8')


    def receive_bytes(self, byte_count):
        """사진은 LF가 아닌 헤더에 적힌 바이트 수만큼 꺼내 반환한다."""
        while len(self.receive_buffer) < byte_count:
            self.receive_into_buffer()
        body, self.receive_buffer = self.receive_buffer[:byte_count], self.receive_buffer[byte_count:]
        return body

    def send(self, *fields, body=b''):
        """텍스트 헤더와 선택적 사진 본문을 함께 보낸다. 반환값은 None."""
        packet = (':'.join(map(str, fields)) + '\n').encode('utf-8')
        if self.closed_event.is_set():
            return
        try:
            with self.send_lock:
                self.connection_socket.sendall(packet + body)
        except OSError:
            self.close()

    def close(self):
        self.closed_event.set()
        try:
            self.connection_socket.shutdown(SHUT_RDWR)
        except OSError:
            pass
        self.connection_socket.close()


def send_list(connection, list_kind, rows, *context):
    connection.send('BEGIN', list_kind, *context, len(rows))
    for row in rows:
        connection.send(*row)
    connection.send('END', list_kind, *context)


# 공통 필드 검사: 모든 기능이 같은 숫자·텍스트 규칙을 사용한다.
def parse_positive_integer(text):
    if not text.isascii() or not text.isdecimal() or text.startswith('0') or len(text) > 10:
        raise ValueError('BAD_VALUE')
    return int(text)


def validate_text(text, max_characters):
    if not text.strip() or len(text) > max_characters or any(char in text for char in ':\r\n'):
        raise ValueError('BAD_VALUE')


# 2. 사용자: 접속마다 번호를 발급한다. 이름은 시연용 식별이며 인증 기능은 아니다.
class UserService:
    def __init__(self):
        self.names = {}                 # user_id -> 이름
        self.user_ids_by_name = {}      # 이름 -> user_id
        self.online_clients = {}       # user_id -> 현재 연결
        self.next_id = 1                # 사용자 ID만 발급한다.

    def broadcast(self, *fields):
        for connection in list(self.online_clients.values()):
            connection.send(*fields)

    def unregister(self, connection):
        if self.online_clients.get(connection.user_id) is not connection:
            return False
        name = self.names[connection.user_id]
        del self.user_ids_by_name[name]
        del self.online_clients[connection.user_id]
        return True

    def handle(self, connection, fields):
        name = fields[1]
        if not 1 <= len(name) <= 20 or not name.replace('_', 'a').isalnum():
            raise ValueError('BAD_NAME')
        if connection.user_id is not None:
            raise ValueError('ALREADY_REGISTERED')
        if name in self.user_ids_by_name:
            raise ValueError('ID_IN_USE')
        user_id = self.next_id
        self.next_id += 1
        self.names[user_id] = name
        self.user_ids_by_name[name] = user_id
        self.online_clients[user_id] = connection
        connection.user_id = user_id
        connection.send('Success', 'ID', user_id, name)


# 3. 상품: 상품 자료를 바꾸는 코드는 이 클래스에만 둔다.
class ProductService:
    def __init__(self, users):
        self.users = users
        self.items = {}                 # item_id -> 상품명·가격·본문·판매자
        self.next_id = 1


    def get_item(self, item_id_text):
        item_id = parse_positive_integer(item_id_text)
        item = self.items.get(item_id)
        if item is None:
            raise ValueError('NO_SUCH_ITEM')
        return dict(item)  # 다른 기능에는 복사본을 주어 직접 변경을 막는다.

    def make_item_row(self, item):
        """목록·검색·상세는 같은 ITEM 형식을 사용한다."""
        seller_id = item['seller_id']
        return ('ITEM', item['id'], seller_id, self.users.names[seller_id],
                item['title'], item['price'], item['description'])

    def handle(self, connection, fields, photo=b''):
        command = fields[0]
        if command in ('SELL', 'EDIT'):
            if command == 'SELL':
                title, price_text, description = fields[1:4]
                if photo:
                    try:
                        with Image.open(BytesIO(photo)) as image:
                            if image.format not in ('PNG', 'JPEG') or max(image.size) > 4096:
                                raise ValueError('BAD_PHOTO')
                            image.load()
                    except (OSError, Image.DecompressionBombError) as error:
                        raise ValueError('BAD_PHOTO') from error
            else:
                title, price_text, description = fields[2:]
            validate_text(title, 80)
            validate_text(description, 300)
            price = parse_positive_integer(price_text)
            if price > 1_000_000_000:
                raise ValueError('BAD_VALUE')

            if command == 'SELL':
                item_id = self.next_id
                self.next_id += 1
                item = {
                    'id': item_id,
                    'seller_id': connection.user_id,
                    'photo': photo,       # 상품 한 개에 사진 바이트 한 개만 보관.
                }
            else:
                item = self.get_item(fields[1])
                if item['seller_id'] != connection.user_id:
                    raise ValueError('FORBIDDEN')
            item.update(title=title, price=price, description=description)
            self.items[item['id']] = item
            connection.send('Success', command, item['id'])
            self.users.broadcast('NOTICE', 'ITEM', item['id'])
        elif command == 'PHOTO':
            item = self.get_item(fields[1])
            photo = item['photo']
            connection.send('PHOTO', item['id'], len(photo), body=photo)
        elif command == 'DETAIL':
            item = self.get_item(fields[1])
            connection.send(*self.make_item_row(item))
        else:
            keyword = ''
            if command == 'SEARCH':
                keyword = fields[1].strip()
                validate_text(keyword, 80)
            rows = []
            for item in self.items.values():
                searchable_text = item['title'] + ' ' + item['description']
                if keyword.casefold() in searchable_text.casefold():
                    rows.append(self.make_item_row(item))
            send_list(connection, 'ITEMS', rows)


# 4. 채팅: 판매자 한 명이 여러 문의방에 참여해도 방별 두 참여자에게만 전달한다.
class ChatService:
    def __init__(self, users, products):
        self.users = users
        self.products = products
        self.rooms = {}                       # room_id -> 참여자·상품·송신 순번
        self.room_ids_by_item_buyer = {}      # (item_id, buyer_id) -> room_id
        self.next_id = 1


    def remove_for_user(self, user_id):
        """끊어진 사용자가 참여했던 방을 제거한다. 대화 복구는 제공하지 않는다."""
        for room in list(self.rooms.values()):
            if user_id in room['members']:
                del self.rooms[room['id']]
                del self.room_ids_by_item_buyer[(room['item_id'], room['members'][1])]
                self.users.broadcast('NOTICE', 'ROOM', room['id'])

    def get_participating_room(self, connection, room_id_text):
        room_id = parse_positive_integer(room_id_text)
        room = self.rooms.get(room_id)
        if room is None:
            raise ValueError('NO_SUCH_ROOM')
        if connection.user_id not in room['members']:
            raise ValueError('FORBIDDEN')
        return room

    def make_room_row(self, room):
        seller_id, buyer_id = room['members']
        item = self.products.get_item(str(room['item_id']))
        return ('ROOM', room['id'], item['id'], seller_id, self.users.names[seller_id],
                buyer_id, self.users.names[buyer_id], item['title'], item['price'])

    def handle(self, connection, fields):
        command = fields[0]
        if command == 'ROOMS':
            rows = [self.make_room_row(room) for room in self.rooms.values()
                    if connection.user_id in room['members']]
            send_list(connection, 'ROOMS', rows)
        elif command == 'ROOM':
            item = self.products.get_item(fields[1])
            if item['seller_id'] == connection.user_id:
                raise ValueError('SELF_CHAT')
            seller_connection = self.users.online_clients.get(item['seller_id'])
            if seller_connection is None:
                raise ValueError('PEER_OFFLINE')
            room_key = (item['id'], connection.user_id)
            room_id = self.room_ids_by_item_buyer.get(room_key)
            if room_id is None:
                room_id = self.next_id
                self.next_id += 1
                self.rooms[room_id] = {'id': room_id, 'item_id': item['id'],
                                      'members': (item['seller_id'], connection.user_id), 'next_seq': 1}
                self.room_ids_by_item_buyer[room_key] = room_id
                seller_connection.send('NOTICE', 'ROOM', room_id)
            connection.send('Success', 'ROOM', room_id, item['id'])
        else:
            room = self.get_participating_room(connection, fields[1])
            message_text = fields[2]
            validate_text(message_text, 500)
            sequence = room['next_seq']
            room['next_seq'] += 1
            row = ('MESSAGE', room['id'], sequence, connection.user_id,
                   self.users.names[connection.user_id], message_text)
            connection.send('Success', 'CHAT', room['id'], sequence)
            for member_id in room['members']:
                member = self.users.online_clients.get(member_id)
                if member is not None:
                    member.send(*row)


# 5. 실행과 분류: 업무 규칙은 서비스에 위임한다. 같은 서버 인스턴스가 자료/잠금을 공유한다.
class Server:
    def __init__(self):
        self.state_lock = Lock()
        self.stop_event = Event()
        self.connections = set()
        self.users = UserService()
        self.products = ProductService(self.users)
        self.chats = ChatService(self.users, self.products)
        self.command_groups = [
            (self.users.handle, {'ID': 2}),
            (self.products.handle, {'SELL': 5, 'LIST': 1, 'SEARCH': 2, 'DETAIL': 2, 'EDIT': 5, 'PHOTO': 2}),
            (self.chats.handle, {'ROOM': 2, 'ROOMS': 1, 'CHAT': 3}),
        ]


    def process_message(self, connection, line):
        """명령과 필드 수를 확인하고 해당 기능으로 전달한다. 반환값은 None."""
        fields = line.split(':')
        command = fields[0]
        photo = b''
        if command == 'SELL':
            # 본문 수신은 공유 자료 잠금 전에 끝낸다. 잘못된 길이는 연결을 종료한다.
            if (len(fields) != 5 or not fields[4].isascii() or not fields[4].isdecimal()
                    or len(fields[4]) > 7 or int(fields[4]) > MAX_PHOTO):
                raise ValueError('BAD_FRAME')
            photo = connection.receive_bytes(int(fields[4]))
        with self.state_lock:
            try:
                if command != 'ID' and connection.user_id is None:
                    raise ValueError('NEED_ID')
                for handler, field_counts in self.command_groups:
                    if command in field_counts:
                        if len(fields) != field_counts[command]:
                            raise ValueError('BAD_FORMAT')
                        if command == 'SELL':
                            handler(connection, fields, photo)
                        else:
                            handler(connection, fields)
                        return
                raise ValueError('UNKNOWN_COMMAND')
            except ValueError as error:
                if len(command) >= 30:
                    command = 'UNKNOWN'
                connection.send('Fail', command, str(error))

    def handle_connection(self, connection):
        try:
            while not self.stop_event.is_set():
                line = connection.receive_line()
                self.process_message(connection, line)
        except ValueError:
            connection.send('Fail', 'PROTOCOL', 'BAD_FRAME')
        except OSError:
            pass
        finally:
            connection.close()
            with self.state_lock:
                if self.users.unregister(connection):
                    self.chats.remove_for_user(connection.user_id)
                self.connections.discard(connection)


    def serve(self, host=HOST, port=PORT):
        server_socket = socket(AF_INET, SOCK_STREAM)
        server_socket.setsockopt(SOL_SOCKET, SO_REUSEADDR, 1)
        try:
            server_socket.bind((host, port))
            server_socket.listen(10)
            server_socket.settimeout(0.5)
            print('서버 시작:', server_socket.getsockname(), '/ 종료: Ctrl+C', flush=True)
            while not self.stop_event.is_set():
                try:
                    connection_socket, address = server_socket.accept()
                except timeout:
                    continue
                connection = ClientConnection(connection_socket)
                with self.state_lock:
                    self.connections.add(connection)
                print('연결:', address, connection_socket, flush=True)
                Thread(target=self.handle_connection, args=(connection,), daemon=True).start()
        except KeyboardInterrupt:
            pass
        finally:
            self.stop_event.set()
            server_socket.close()
            with self.state_lock:
                remaining_connections = list(self.connections)
            for connection in remaining_connections:
                connection.close()


# 6. 파일을 직접 실행할 때만 서버를 시작한다.
if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--port', type=int, default=PORT)
    Server().serve(port=parser.parse_args().port)
