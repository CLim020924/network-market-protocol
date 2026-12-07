"""학습용 기본 프레임. Client의 각 메서드 내용은 단계별로 채운다."""
from socket import socket, AF_INET, SOCK_STREAM, SHUT_RDWR, timeout
from threading import Thread, Lock, Event
from queue import Queue, Empty

HOST = '127.0.0.1'
PORT = 5070

class Client:

    # 1. 사용자별 클라이언트 상태
    def __init__(self, host=HOST, port=PORT, echo=False):
        # 객체가 보관할 값을 준비 — 이 자리에 구현
        pass

    def emit(self, event_kind, **data):
        # 해석한 결과를 화면에 전달 — 이 자리에 구현
        pass


    # 2. 서버 접속
    def connect(self, name):
        # 서버 접속과 이름 등록 — 이 자리에 구현
        pass


    # 3. 공통 송수신
    def send(self, command, *fields):
        # 요청 전송 — 이 자리에 구현
        pass

    def send_line(self, *fields):
        # 요청 한 줄 만들기·전송 — 이 자리에 구현
        pass

    def receive_into_buffer(self, deadline=None):
        # 받은 바이트를 수신 버퍼에 누적 — 이 자리에 구현
        pass

    def receive_line(self):
        # 수신 버퍼에서 LF까지 한 메시지를 꺼내기 — 이 자리에 구현
        pass

    def receive_bytes(self, byte_count):
        # 사진 크기만큼 원본 바이트 꺼내기 — 이 자리에 구현
        pass

    def listen_for_messages(self):
        # 클라이언트 수신 반복 — 이 자리에 구현
        pass

    def close(self):
        # 연결 정리 — 이 자리에 구현
        pass


    # 4. 응답 분류·해석
    def handle_message(self, fields):
        # 클라이언트 응답 분류 — 이 자리에 구현
        pass

    def handle_snapshot(self, fields):
        # 목록·대화 기록 수신 묶음 처리 — 이 자리에 구현
        pass

    def handle_item(self, fields):
        # 상품 요청 처리 — 이 자리에 구현
        pass

    def handle_chat(self, fields):
        # 방·채팅 요청 또는 응답 처리 — 이 자리에 구현
        pass

    def handle_photo(self, fields):
        # 사진 요청 또는 응답 처리 — 이 자리에 구현
        pass

    def handle_notice(self, fields):
        # 서버 알림 처리 — 이 자리에 구현
        pass

    def update_order_status(self, order_id, status):
        # 주문 상태·화면 반영 — 이 자리에 구현
        pass

    def handle_success(self, fields):
        # 성공 응답 처리 — 이 자리에 구현
        pass

    def handle_failure(self, fields):
        # 실패 응답 처리 — 이 자리에 구현
        pass


    # 5. 상품 요청
    def create_item(self, title, price, description):
        # 상품 등록 요청 — 이 자리에 구현
        pass

    def edit_item(self, item_id, title, price, description):
        # 상품 수정 요청 — 이 자리에 구현
        pass

    def list_items(self, keyword=''):
        # 목록·검색 요청 — 이 자리에 구현
        pass

    def detail(self, item_id):
        # 상품 상세 요청 — 이 자리에 구현
        pass


    # 6. 방·채팅 요청
    def open_room(self, item_id):
        # 문의방 요청 — 이 자리에 구현
        pass

    def list_rooms(self):
        # 내 방 목록 요청 — 이 자리에 구현
        pass

    def history(self, room_id):
        # 과거 대화 요청 — 이 자리에 구현
        pass

    def chat(self, room_id, message_text):
        # 채팅 요청 — 이 자리에 구현
        pass


    # 7. 주문 요청
    def buy(self, item_id):
        # 예약 요청 — 이 자리에 구현
        pass

    def pay(self, order_id, success=True):
        # 모의 결제 요청 — 이 자리에 구현
        pass

    def cancel(self, order_id):
        # 예약 취소 요청 — 이 자리에 구현
        pass


    # 8. 사진 요청·파일 처리
    def get_photo(self, item_id):
        # 사진 다운로드 요청 — 이 자리에 구현
        pass

    def save_photo(self, item_id, path):
        # 받은 사진 저장 — 이 자리에 구현
        pass

    def wait_photo(self):
        # 사진 전송 단계 응답 대기 — 이 자리에 구현
        pass

    def upload_photo(self, item_id, path):
        # 사진 업로드 — 이 자리에 구현
        pass


# 9. 클라이언트 실행
def main():
    # 사용자 입력·클라이언트 실행 — 이 자리에 구현
    pass


if __name__ == '__main__':
    main()
