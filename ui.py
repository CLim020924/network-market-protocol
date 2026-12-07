"""상품·문의방·실시간 채팅의 화면 표시와 입력만 담당한다."""
from queue import Empty
from io import BytesIO
import tkinter as tk
from tkinter import ttk, filedialog
from PIL import Image, ImageTk

GREEN, BG = '#167250', '#f4f6f3'
ERRORS = {'FORBIDDEN': '권한이 없습니다.', 'NO_SUCH_ITEM': '상품을 찾지 못했습니다.',
          'NO_SUCH_ROOM': '문의방을 찾지 못했습니다.', 'SELF_CHAT': '내 상품에는 문의할 수 없습니다.',
          'PEER_OFFLINE': '상품 등록자가 접속 중이 아닙니다.',
          'PHOTO_SIZE': '사진은 1 MiB 이하의 파일 한 장을 선택하세요.',
          'BAD_PHOTO': '4096픽셀 이하의 정상적인 PNG/JPEG 사진을 선택하세요.',
          'BAD_VALUE': '입력값을 확인하세요. 콜론과 줄바꿈은 사용할 수 없습니다.'}


class MarketView:
    def __init__(self, root, client):
        self.root, self.client = root, client
        self.items, self.rooms, self.messages = {}, {}, {}
        self.photo = None              # Tk 사진 객체를 보관해야 화면에서 사라지지 않는다.
        self.item_id = self.room_id = None
        self.refresh_pending = False
        self.logs = []
        root.title(f'중고거래 검토본 · {client.name} · 사용자 {client.user_id}')
        root.geometry('1060x800+40+20')
        root.minsize(1000, 760)
        root.configure(bg=BG)
        root.option_add('*Font', ('맑은 고딕', 10))
        style = ttk.Style(root)
        style.theme_use('clam')
        style.configure('TFrame', background=BG)
        style.configure('TLabel', background=BG)
        style.configure('TButton', padding=(9, 6))
        style.configure('Treeview', rowheight=30)
        style.configure('TNotebook.Tab', padding=(20, 9))
        head = tk.Frame(root, bg=GREEN, padx=20, pady=12)
        head.pack(fill='x')
        tk.Label(head, text='중고거래', bg=GREEN, fg='white', font=('맑은 고딕', 19, 'bold')).pack(side='left')
        tk.Label(head, text=f'{client.name} · 사용자 ID {client.user_id}', bg=GREEN, fg='white').pack(side='right')
        self.tabs = ttk.Notebook(root)
        self.tabs.pack(fill='both', expand=True, padx=16, pady=12)
        self.products, self.chat = ttk.Frame(self.tabs, padding=10), ttk.Frame(self.tabs, padding=10)
        self.tabs.add(self.products, text='상품')
        self.tabs.add(self.chat, text='내 채팅방')
        self.build_products()
        self.build_chat()
        footer = ttk.Frame(root, padding=(16, 0, 16, 10))
        footer.pack(fill='x')
        self.status = tk.StringVar(value='상품을 등록하거나 다른 사용자의 상품에 문의해 보세요.')
        ttk.Label(footer, textvariable=self.status, wraplength=860).pack(side='left')
        ttk.Button(footer, text='통신 기록', command=self.show_log).pack(side='right')
        root.protocol('WM_DELETE_WINDOW', self.close)
        self.poll_job = root.after(60, self.poll)

    def build_products(self):
        bar = ttk.Frame(self.products)
        bar.pack(fill='x', pady=(0, 10))
        self.keyword = tk.StringVar()
        entry = ttk.Entry(bar, textvariable=self.keyword, width=32)
        entry.pack(side='left')
        entry.bind('<Return>', lambda _: self.refresh())
        ttk.Button(bar, text='검색·새로고침', command=self.refresh).pack(side='left', padx=8)
        ttk.Button(bar, text='상품 등록', command=self.post).pack(side='right')
        body = ttk.Frame(self.products)
        body.pack(fill='both', expand=True)
        self.item_tree = ttk.Treeview(body, columns=('id', 'title', 'price', 'seller'), show='headings')
        for key, title, width in [('id', '번호', 45), ('title', '상품', 170), ('price', '가격', 85),
                                  ('seller', '판매자', 100)]:
            self.item_tree.heading(key, text=title)
            self.item_tree.column(key, width=width, stretch=key == 'title')
        self.item_tree.pack(side='left', fill='both', expand=True)
        self.item_tree.bind('<<TreeviewSelect>>', self.select_item)
        detail = ttk.Frame(body, width=310, padding=(14, 0, 0, 0))
        detail.pack(side='left', fill='y')
        detail.pack_propagate(False)
        self.title = ttk.Label(detail, text='상품 상세', font=('맑은 고딕', 14, 'bold'), wraplength=285)
        self.title.pack(anchor='w', pady=9)
        self.description = ttk.Label(detail, text='', wraplength=285)
        self.description.pack(anchor='w', pady=(0, 10))
        self.photo_label = ttk.Label(detail, text='사진 없음')
        self.photo_label.pack(anchor='w', pady=(0, 10))
        row = ttk.Frame(detail)
        row.pack(fill='x', pady=9)
        ttk.Button(row, text='문의하기', command=lambda: self.selected(self.client.chats.open_room)).pack(side='left')
        ttk.Button(row, text='수정', command=lambda: self.post(edit=True)).pack(side='left')

    def build_chat(self):
        bar = ttk.Frame(self.chat)
        bar.pack(fill='x', pady=(0, 10))
        ttk.Label(bar, text='상품별·상대별 문의방에서 실시간으로 대화합니다.').pack(side='left')
        ttk.Button(bar, text='내 방 새로고침', command=lambda: self.safe(self.client.chats.list_rooms)).pack(side='right')
        body = ttk.Frame(self.chat)
        body.pack(fill='both', expand=True)
        self.room_tree = ttk.Treeview(body, columns=('title', 'other'), show='headings', selectmode='browse')
        self.room_tree.heading('title', text='상품 · 방 번호')
        self.room_tree.heading('other', text='대화 상대')
        self.room_tree.column('title', width=170)
        self.room_tree.column('other', width=90)
        self.room_tree.pack(side='left', fill='y', padx=(0, 12))
        self.room_tree.bind('<<TreeviewSelect>>', self.select_room)
        right = ttk.Frame(body)
        right.pack(side='left', fill='both', expand=True)
        self.chat_title = ttk.Label(right, text='대화할 방을 선택하세요.')
        self.chat_title.pack(anchor='w', pady=(0, 8))
        self.chat_text = tk.Text(right, state='disabled', wrap='word', padx=12, pady=12, relief='flat')
        self.chat_text.pack(fill='both', expand=True)
        row = ttk.Frame(right)
        row.pack(fill='x', pady=(8, 0))
        self.message = tk.StringVar()
        entry = ttk.Entry(row, textvariable=self.message)
        entry.pack(side='left', fill='x', expand=True)
        entry.bind('<Return>', lambda _: self.send_chat())
        ttk.Button(row, text='보내기', command=self.send_chat).pack(side='left', padx=(8, 0))

    def safe(self, function, *args):
        try:
            function(*args)
            return True
        except (OSError, ValueError) as error:
            self.status.set(ERRORS.get(str(error), str(error)))
            return False


    def selected(self, function):
        if self.item_id is not None:
            self.safe(function, self.item_id)

    def refresh(self):
        if not self.safe(self.client.products.list_items, self.keyword.get().strip()):
            return
        self.safe(self.client.chats.list_rooms)

    def select_item(self, _=None):
        chosen = self.item_tree.selection()
        if chosen:
            self.item_id = int(chosen[0])
            self.photo = None
            self.photo_label.configure(image='', text='사진 불러오는 중')
            self.show_item(self.items[self.item_id])
            self.safe(self.client.products.detail, self.item_id)

    def show_item(self, item):
        self.title.configure(text=item['title'])
        self.description.configure(text=f"{item['price']:,}원\n"
                                        f"판매자 {item['seller_name']} · 상품 #{item['id']}\n\n{item['description']}")

    def post(self, edit=False):
        item = self.items.get(self.item_id, {}) if edit else {}
        if edit and (not item or item['seller_id'] != self.client.user_id):
            self.status.set('내 상품을 선택한 뒤 수정하세요.')
            return
        dialog = tk.Toplevel(self.root)
        dialog.title('상품 수정' if edit else '상품 등록')
        dialog.geometry('450x450')
        dialog.transient(self.root)
        dialog.grab_set()
        panel = ttk.Frame(dialog, padding=20)
        panel.pack(fill='both', expand=True)
        values = []
        for label, key in [('상품 이름', 'title'), ('가격 (원)', 'price'), ('상품 설명', 'description')]:
            ttk.Label(panel, text=label).pack(anchor='w', pady=(8, 3))
            value = tk.StringVar(value=item.get(key, ''))
            values.append(value)
            ttk.Entry(panel, textvariable=value).pack(fill='x')
        photo_data = b''
        if not edit:
            photo_name = tk.StringVar(value='사진 없음 (선택 사항)')
            def choose_photo():
                nonlocal photo_data
                path = filedialog.askopenfilename(parent=dialog, filetypes=[('사진', '*.png *.jpg *.jpeg')])
                if path:
                    try:
                        photo_data = self.client.products.read_photo(path)
                        photo_name.set('사진 한 장 선택됨')
                    except (OSError, ValueError) as error:
                        photo_name.set(ERRORS.get(str(error), str(error)))
            ttk.Label(panel, textvariable=photo_name).pack(anchor='w', pady=(12, 3))
            ttk.Button(panel, text='사진 한 장 선택', command=choose_photo).pack(anchor='w')

        def submit():
            title, price, description = [value.get().strip() for value in values]
            method = self.client.products.edit_item if edit else self.client.products.create_item
            args = (item['id'], title, price, description) if edit else (title, price, description, photo_data)
            if self.safe(method, *args):
                dialog.destroy()

        ttk.Button(panel, text='저장', command=submit).pack(fill='x', side='bottom')


    def select_room(self, _=None):
        chosen = self.room_tree.selection()
        if chosen:
            self.room_id = int(chosen[0])
            self.render_chat()

    def render_chat(self):
        room = self.rooms.get(self.room_id)
        if room:
            other = room['buyer_name'] if room['seller_id'] == self.client.user_id else room['seller_name']
            self.chat_title.configure(text=f"{room['title']} · {other}님과 대화 · 방 #{room['id']}")
        self.chat_text.configure(state='normal')
        self.chat_text.delete('1.0', 'end')
        for message in sorted(self.messages.get(self.room_id, {}).values(), key=lambda message: message['seq']):
            self.chat_text.insert('end', f"{message['sender_name']}\n{message['text']}\n\n")
        self.chat_text.see('end')
        self.chat_text.configure(state='disabled')

    def send_chat(self):
        if self.room_id is not None and self.message.get().strip():
            if self.safe(self.client.chats.chat, self.room_id, self.message.get().strip()):
                self.message.set('')


    def show_log(self):
        window = tk.Toplevel(self.root)
        window.title('통신 기록 · ' + self.client.name)
        text = tk.Text(window, wrap='word', width=100, height=25)
        text.pack(fill='both', expand=True)
        text.insert('1.0', '\n'.join(self.logs))
        text.configure(state='disabled')

    def handle_event(self, event):
        kind = event['type']
        if kind == 'wire':
            self.logs.append(('보냄 ' if event['direction'] == 'send' else '받음 ') + event['text'])
        elif kind in ('items', 'rooms'):
            values = {record['id']: record for record in event['values']}
            tree, selected = (self.item_tree, self.item_id) if kind == 'items' else (self.room_tree, self.room_id)
            tree.delete(*tree.get_children())
            if kind == 'items':
                self.items = values
                for item_id, item in values.items():
                    tree.insert('', 'end', iid=str(item_id), values=(item_id, item['title'], f"{item['price']:,}원", item['seller_name']))
            else:
                self.rooms = values
                self.messages = {room_id: messages for room_id, messages in self.messages.items() if room_id in values}
                for room_id, room in values.items():
                    other = room['buyer_name'] if room['seller_id'] == self.client.user_id else room['seller_name']
                    tree.insert('', 'end', iid=str(room_id), values=(f"#{room_id} {room['title']}", other))
            if selected in values:
                tree.selection_set(str(selected))
            elif kind == 'items':
                self.item_id = None
                self.title.configure(text='상품 상세')
                self.description.configure(text='')
                self.photo = None
                self.photo_label.configure(image='', text='사진 없음')
            else:
                self.room_id = None
                self.chat_title.configure(text='대화할 방을 선택하세요.')
                self.render_chat()
        elif kind == 'item':
            self.items[event['item']['id']] = event['item']
            if event['item']['id'] == self.item_id:
                self.show_item(event['item'])
        elif kind == 'photo':
            if event['item_id'] == self.item_id:
                self.photo = None
                if event['data']:
                    with Image.open(BytesIO(event['data'])) as image:
                        image.thumbnail((280, 200))
                        self.photo = ImageTk.PhotoImage(image, master=self.root)
                self.photo_label.configure(image=self.photo or '', text='' if self.photo else '사진 없음')
        elif kind == 'message':
            room_id = event['room_id']
            self.messages.setdefault(room_id, {})[event['message']['seq']] = event['message']
            self.status.set(f"방 #{room_id}에 메시지가 도착했습니다.")
            if room_id == self.room_id:
                self.render_chat()
        elif kind == 'notice':
            self.refresh_pending = True
        elif kind == 'success':
            if event['command'] in ('SELL', 'EDIT'):
                self.status.set(f"상품 #{event['item_id']} 저장 완료")
                self.refresh_pending = True
            elif event['command'] == 'ROOM':
                self.room_id = event['room_id']
                self.tabs.select(self.chat)
                self.safe(self.client.chats.list_rooms)
        elif kind == 'error':
            self.status.set(ERRORS.get(event['reason'], event['reason']))
        elif kind == 'closed':
            self.status.set('서버 연결이 종료되었습니다.')

    def poll(self):
        try:
            while True:
                self.handle_event(self.client.events.get_nowait())
        except Empty:
            pass
        if self.refresh_pending and not self.client.stop_event.is_set():
            self.refresh_pending = False
            self.refresh()
        self.poll_job = self.root.after(60, self.poll)

    def close(self):
        self.root.after_cancel(self.poll_job)
        self.client.close()
        self.root.destroy()


def run(client):
    root = tk.Tk()
    MarketView(root, client)
    root.mainloop()
