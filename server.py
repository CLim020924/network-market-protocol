from socket import socket, AF_INET, SOCK_STREAM, SOL_SOCKET, SO_REUSEADDR

HOST = '127.0.0.1'
PORT = 5070

# 서버가 연결 요청을 받을 소켓을 만든다.
server_socket = socket(AF_INET, SOCK_STREAM)
server_socket.setsockopt(SOL_SOCKET, SO_REUSEADDR, 1)
cs = None

try:
    server_socket.bind((HOST, PORT))
    server_socket.listen(10)
    print('서버 준비:', server_socket.getsockname(), flush=True)

    # 접속 한 건을 받아 그 연결 전용 소켓과 상대 주소를 얻는다.
    cs, address = server_socket.accept()
    print('클라이언트 연결:', address, flush=True)

    # 연결을 유지한다. 상대가 종료하면 recv가 빈 바이트를 반환한다.
    while True:
        data = cs.recv(1024)
        if not data:
            break
except (OSError, KeyboardInterrupt) as error:
    print('서버 종료:', error, flush=True)
finally:
    if cs is not None:
        cs.close()
    server_socket.close()
    print('소켓 정리 완료', flush=True)
