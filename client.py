"""3단계: 이름을 등록하고 서버가 발급한 ID로 연결을 유지하는 콘솔 클라이언트."""
from socket import socket, AF_INET, SOCK_STREAM, SHUT_RDWR, timeout
from threading import Thread, Event

HOST = '127.0.0.1'
PORT = 5070
MAX_LINE = 4096


# 1. 실행 한 번마다 독립된 Client 객체와 소켓을 사용한다.
class Client:
    def __init__(self, host=HOST, port=PORT):
        self.host = host
        self.port = port
        self.connection_socket = None
        self.user_id = None
        self.name = ''
        self.receive_buffer = b''
        self.stop_event = Event()
        self.registration_done = Event()
        self.registration_error = None

    # 2. TCP 연결 후 이름 등록. 성공하면 서버가 정한 정수 ID를 반환한다.
    def connect(self, name):
        self.name = name.strip()
        self.connection_socket = socket(AF_INET, SOCK_STREAM)
        try:
            self.connection_socket.settimeout(3)
            self.connection_socket.connect((self.host, self.port))
            self.connection_socket.settimeout(1)
            Thread(target=self.listen_for_messages, daemon=True).start()
            self.send('ID', self.name)
            registered = self.registration_done.wait(5)
            if not registered or self.user_id is None:
                raise ValueError(self.registration_error or 'CONNECTION_CLOSED')
            return self.user_id
        except (OSError, ValueError):
            self.close()
            raise

    # 3. 요청: 콜론으로 필드를 구분하고 LF로 메시지 끝을 구분한다.
    def send(self, command, *fields):
        text_fields = list(map(str, (command, *fields)))
        for field in text_fields:
            if any(char in field for char in ':\r\n'):
                raise ValueError('BAD_VALUE')
        packet = (':'.join(text_fields) + '\n').encode('utf-8')
        if len(packet) - 1 > MAX_LINE:
            raise ValueError('MESSAGE_TOO_LONG')
        if self.stop_event.is_set() or self.connection_socket is None:
            raise OSError('CONNECTION_CLOSED')
        self.connection_socket.sendall(packet)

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

    # 4. 수신은 별도 스레드에서 계속 진행하여 input 대기 중에도 종료를 감지한다.
    def listen_for_messages(self):
        try:
            while not self.stop_event.is_set():
                line = self.receive_line()
                print('\n[서버 응답]', line, flush=True)
                self.handle_message(line.split(':'))
        except (OSError, ValueError, IndexError) as error:
            if not self.stop_event.is_set():
                print('수신 종료:', error, flush=True)
        finally:
            self.stop_event.set()
            self.registration_done.set()
            self.connection_socket.close()
            print('서버 연결 종료. 입력 대기 중이면 Enter를 누르세요.', flush=True)

    def handle_message(self, fields):
        if fields[:2] == ['Success', 'ID']:
            _, _, user_id, name, registration_status = fields
            self.user_id = int(user_id)
            self.name = name
            self.registration_done.set()
        elif fields[:2] == ['Fail', 'ID']:
            self.registration_error = fields[-1]
            self.registration_done.set()

    # 5. 정상 종료 요청을 보내고 이 클라이언트의 소켓을 정리한다.
    def close(self):
        if self.connection_socket is None or self.stop_event.is_set():
            return
        try:
            if self.user_id is not None:
                self.send('QUIT')
        except (OSError, ValueError):
            pass
        self.stop_event.set()
        try:
            self.connection_socket.shutdown(SHUT_RDWR)
        except OSError:
            pass
        self.connection_socket.close()


def main():
    client = Client()
    try:
        name = input('사용자 이름: ')
        user_id = client.connect(name)
        print(f'접속 완료: {client.name} / 사용자 ID {user_id}', flush=True)
        print('내 소켓 주소:', client.connection_socket.getsockname(), flush=True)
        input('연결 유지 중입니다. 종료하려면 Enter를 누르세요: ')
    except (OSError, ValueError, KeyboardInterrupt, EOFError) as error:
        print('클라이언트 종료:', error, flush=True)
    finally:
        client.close()


if __name__ == '__main__':
    main()
