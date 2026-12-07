from socket import socket, AF_INET, SOCK_STREAM

HOST = '127.0.0.1'
PORT = 5070

# 이 클라이언트가 서버와 통신할 소켓을 만든다.
client_socket = socket(AF_INET, SOCK_STREAM)

try:
    client_socket.connect((HOST, PORT))
    print('서버 연결 완료:', client_socket.getsockname(), flush=True)

    # Enter를 누르기 전까지 연결을 유지한다.
    input('연결 유지 중입니다. 종료하려면 Enter를 누르세요: ')
except (OSError, KeyboardInterrupt, EOFError) as error:
    print('클라이언트 종료:', error, flush=True)
finally:
    client_socket.close()
    print('소켓 정리 완료', flush=True)
