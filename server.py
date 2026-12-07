"""3단계: 다중 TCP 접속과 사용자 ID 등록. 다른 서비스 기능은 이후 단계에서 추가한다."""
from socket import socket, AF_INET, SOCK_STREAM, SOL_SOCKET, SO_REUSEADDR, SHUT_RDWR, timeout
from threading import Thread, Lock, Event
from queue import Queue

HOST = '127.0.0.1'
PORT = 5070
MAX_LINE = 4096

# 사용자 정보와 현재 접속을 분리하여 같은 서버에서 재접속한 사용자를 구분한다.
users = {}                     # user_id -> 이름
user_ids_by_name = {}          # 이름 -> user_id
online_clients = {}            # user_id -> 현재 연결 객체
next_ids = {'user': 1}
connections = set()            # ID 등록 전 연결도 포함한다.
state_lock = Lock()
server_stop_event = Event()


# 1. 연결 하나의 소켓·수신 버퍼·송신 큐
class ClientConnection:
    def __init__(self, connection_socket):
        self.connection_socket = connection_socket
        self.user_id = None
        self.receive_buffer = b''
        self.send_queue = Queue()
        self.closed_event = Event()
        connection_socket.settimeout(1)

    def receive_into_buffer(self):
        """recv 결과를 버퍼에 누적하고 상대 종료 시 예외를 발생시킨다."""
        while not server_stop_event.is_set() and not self.closed_event.is_set():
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
        """LF까지 한 헤더를 꺼내 UTF-8 문자열로 반환한다. 나머지는 버퍼에 남긴다."""
        while b'\n' not in self.receive_buffer:
            if len(self.receive_buffer) > MAX_LINE:
                raise ValueError('BAD_FRAME')
            self.receive_into_buffer()
        raw_line, self.receive_buffer = self.receive_buffer.split(b'\n', 1)
        if len(raw_line) > MAX_LINE or b'\r' in raw_line:
            raise ValueError('BAD_FRAME')
        return raw_line.decode('utf-8')

    def send_queued_messages(self):
        """이 연결의 실제 sendall은 송신 스레드 한 곳에서 수행한다."""
        try:
            while not self.closed_event.is_set():
                packet = self.send_queue.get()
                if packet is None:
                    break
                self.connection_socket.sendall(packet)
        except OSError:
            pass
        finally:
            self.close()

    def close(self):
        self.closed_event.set()
        try:
            self.connection_socket.shutdown(SHUT_RDWR)
        except OSError:
            pass
        self.connection_socket.close()
        self.send_queue.put(None)


def queue_message(connection, *fields):
    """필드를 콜론으로 연결하고 LF를 붙여 송신 큐에 넣는다. 반환값은 None."""
    if connection.closed_event.is_set():
        return
    header = ':'.join(map(str, fields)) + '\n'
    packet = header.encode('utf-8')
    connection.send_queue.put(packet)


def create_id(id_kind):
    """종류별 다음 정수를 반환하고 카운터를 증가시킨다. ID를 재사용하지 않는다."""
    new_id = next_ids[id_kind]
    next_ids[id_kind] += 1
    return new_id


# 2. 사용자 이름 등록과 서버 ID 발급
def handle_user(connection, fields):
    command = fields[0]
    if command == 'QUIT':
        queue_message(connection, 'Success', 'QUIT')
        return

    name = fields[1]
    if not 1 <= len(name) <= 20 or not name.replace('_', 'a').isalnum():
        raise ValueError('BAD_NAME')
    if connection.user_id is not None:
        raise ValueError('ALREADY_REGISTERED')
    user_id = user_ids_by_name.get(name)
    if user_id in online_clients:
        raise ValueError('ID_IN_USE')

    registration_status = 'RETURNING'
    if user_id is None:
        user_id = create_id('user')
        users[user_id] = name
        user_ids_by_name[name] = user_id
        registration_status = 'NEW'
    connection.user_id = user_id
    online_clients[user_id] = connection
    queue_message(connection, 'Success', 'ID', user_id, name, registration_status)
    print('사용자 등록:', user_id, name, connection.connection_socket, flush=True)


# 3. 요청 구분: 이 단계에서 사용하는 명령은 ID와 QUIT이다.
COMMAND_FIELDS = {'ID': 2, 'QUIT': 1}


def process_message(connection, line):
    fields = line.split(':')
    command = fields[0]
    with state_lock:
        try:
            if command != 'ID' and connection.user_id is None:
                raise ValueError('NEED_ID')
            if command not in COMMAND_FIELDS:
                raise ValueError('UNKNOWN_COMMAND')
            if len(fields) != COMMAND_FIELDS[command]:
                raise ValueError('BAD_FORMAT')
            handle_user(connection, fields)
            return command != 'QUIT'
        except ValueError as error:
            if len(command) >= 30:
                command = 'UNKNOWN'
            queue_message(connection, 'Fail', command, str(error))
    return True


# 4. 사용자별 수신 처리: 이 스레드의 connection은 한 사용자 연결이다.
def handle_connection(connection):
    Thread(target=connection.send_queued_messages, daemon=True).start()
    try:
        while not server_stop_event.is_set():
            line = connection.receive_line()
            if not process_message(connection, line):
                break
    except ValueError:
        queue_message(connection, 'Fail', 'PROTOCOL', 'BAD_FRAME')
    except OSError:
        pass
    finally:
        with state_lock:
            if online_clients.get(connection.user_id) is connection:
                del online_clients[connection.user_id]
            connections.discard(connection)
            connection.send_queue.put(None)


# 5. 서버 시작: accept 반복과 사용자별 스레드로 여러 연결을 동시에 유지한다.
def serve(host=HOST, port=PORT):
    server_socket = socket(AF_INET, SOCK_STREAM)
    server_socket.setsockopt(SOL_SOCKET, SO_REUSEADDR, 1)
    try:
        server_socket.bind((host, port))
        server_socket.listen(10)
        server_socket.settimeout(0.5)
        print('서버 시작:', server_socket.getsockname(), '/ 종료: Ctrl+C', flush=True)
        while not server_stop_event.is_set():
            try:
                connection_socket, address = server_socket.accept()
            except timeout:
                continue
            connection = ClientConnection(connection_socket)
            with state_lock:
                connections.add(connection)
            print('연결:', address, connection_socket, flush=True)
            Thread(target=handle_connection, args=(connection,), daemon=True).start()
    except KeyboardInterrupt:
        pass
    finally:
        server_stop_event.set()
        server_socket.close()
        with state_lock:
            remaining_connections = list(connections)
        for connection in remaining_connections:
            connection.close()


if __name__ == '__main__':
    serve()
