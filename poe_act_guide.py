import tkinter as tk
from tkinter import ttk, filedialog, messagebox
import threading
import time
import os
import csv
import re
import logging
import json
import traceback
from queue import Queue

# --- 설정 ---
class AppConfig:
    GUIDE_CSV_PATH = "act_guide.csv"
    PROGRESS_JSON_PATH = "progress.json"
    DEBUG_LOG_FILE = "guide_debug.log"
    ERROR_LOG_FILE = "error_log.txt"
    DEFAULT_LOG_PATH = r"C:\Daum Games\Path of Exile\logs\KakaoClient.txt"
    POLL_INTERVAL = 0.5
    WINDOW_ALPHA = 0.8  # 약간 더 선명하게
    QUEUE_CHECK_INTERVAL = 100

# --- 로깅 설정 ---
for handler in logging.root.handlers[:]:
    logging.root.removeHandler(handler)
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler(AppConfig.DEBUG_LOG_FILE, 'w', 'utf-8'),
        logging.StreamHandler()
    ]
)

# --- 유틸리티 함수 ---
def load_json_data(path, default={}):
    """JSON 파일을 안전하게 로드하는 함수"""
    try:
        with open(path, 'r', encoding='utf-8') as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return default

def save_json_data(path, data):
    """JSON 파일을 안전하게 저장하는 함수"""
    try:
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=4)
    except Exception as e:
        logging.error(f"JSON 저장 오류 ({path}): {e}", exc_info=True)

def get_act_number(row_id):
    """CSV ID로부터 정확한 액트 번호를 계산"""
    if not row_id:
        return 1  # ID가 없으면 기본값 1 반환
    parts = row_id.split('_')
    # ID 형식이 'x_y_z' 와 같고, 두 번째 부분이 숫자인지 확인
    if len(parts) >= 2 and parts[1].isdigit():
        # 두 번째 숫자가 바로 액트 번호이므로 그대로 반환
        return int(parts[1])
    # 형식이 맞지 않는 경우, 기본값 1 반환
    return 1

class CharacterSelector(tk.Toplevel):
    """캐릭터를 선택하거나 새로 생성하는 창"""
    def __init__(self, parent):
        super().__init__(parent)
        self.title("캐릭터 선택")
        self.geometry("350x450+300+300")
        self.grab_set()
        self.protocol("WM_DELETE_WINDOW", self._cancel)
        self.resizable(False, False)

        self.result = None
        self.progress_data = load_json_data(AppConfig.PROGRESS_JSON_PATH)

        # 헤더
        header_frame = ttk.Frame(self, padding=15)
        header_frame.pack(fill="x")
        ttk.Label(header_frame, text="🎮 캐릭터 선택", font=("Malgun Gothic", 12, "bold")).pack()

        # 새 캐릭터 생성 섹션
        new_frame = ttk.LabelFrame(self, text="새 캐릭터 생성", padding=10)
        new_frame.pack(fill="x", padx=15, pady=(0, 10))
        
        ttk.Label(new_frame, text="캐릭터명:").pack(side="left", padx=(0, 5))
        self.name_entry = ttk.Entry(new_frame, width=20, font=("Malgun Gothic", 10))
        self.name_entry.pack(side="left", padx=(0, 5))
        ttk.Button(new_frame, text="생성", command=self._create_new).pack(side="left")
        self.name_entry.bind("<Return>", lambda e: self._create_new())

        # 기존 캐릭터 섹션
        ttk.Separator(self, orient='horizontal').pack(fill='x', padx=20, pady=5)
        ttk.Label(self, text="기존 캐릭터 선택", font=("Malgun Gothic", 10, "bold")).pack(pady=5)

        list_frame = ttk.Frame(self, padding=10)
        list_frame.pack(fill="both", expand=True)

        self.listbox = tk.Listbox(list_frame, font=("Malgun Gothic", 10), selectmode='single', height=12)
        self.listbox.pack(side="left", fill="both", expand=True)
        self.listbox.bind("<Double-Button-1>", self._on_double_click)

        scrollbar = ttk.Scrollbar(list_frame, orient="vertical", command=self.listbox.yview)
        scrollbar.pack(side="right", fill="y")
        self.listbox.config(yscrollcommand=scrollbar.set)

        self.char_list = []
        self._refresh_list()

        # 버튼 프레임
        btn_frame = ttk.Frame(self, padding=10)
        btn_frame.pack(fill="x")
        
        ttk.Button(btn_frame, text="선택", command=self._select_char).pack(side="left", expand=True, padx=2)
        ttk.Button(btn_frame, text="삭제", command=self._delete_char).pack(side="left", expand=True, padx=2)
        ttk.Button(btn_frame, text="취소", command=self._cancel).pack(side="left", expand=True, padx=2)

    def _refresh_list(self):
        """캐릭터 목록 새로고침"""
        self.listbox.delete(0, tk.END)
        self.char_list = []
        
        if self.progress_data:
            # CSV 데이터를 로드하여 액트 번호 정확히 표시
            guide_data = self._load_guide_for_display()
            
            for char_name, data in sorted(self.progress_data.items()):
                if char_name == '__temp__': 
                    continue
                self.char_list.append(char_name)
                index = data if isinstance(data, int) else data.get('index', 0)
                
                # 정확한 액트 번호 계산
                if index < len(guide_data):
                    act_num = get_act_number(guide_data[index].get('id', ''))
                    area = guide_data[index].get('area_name', '알 수 없음')
                    self.listbox.insert(tk.END, f"{char_name} (액트 {act_num} - {area})")
                else:
                    self.listbox.insert(tk.END, f"{char_name} (진행도: {index})")
        
        if not self.char_list:
            self.listbox.insert(tk.END, "(저장된 캐릭터가 없습니다)")
            self.listbox.config(state="disabled")
        else:
            self.listbox.config(state="normal")

    def _load_guide_for_display(self):
        """표시용 가이드 데이터 로드"""
        if not os.path.exists(AppConfig.GUIDE_CSV_PATH):
            return []
        try:
            with open(AppConfig.GUIDE_CSV_PATH, 'r', encoding='utf-8') as f:
                return list(csv.DictReader(f))
        except:
            return []

    def _create_new(self):
        """새 캐릭터 생성"""
        char_name = self.name_entry.get().strip()
        if not char_name:
            messagebox.showwarning("입력 오류", "캐릭터명을 입력해주세요.")
            return
        
        if char_name in self.progress_data:
            if messagebox.askyesno("캐릭터 존재", f"'{char_name}' 캐릭터가 이미 존재합니다.\n해당 캐릭터로 계속하시겠습니까?"):
                index = self.progress_data[char_name]
                if isinstance(index, dict):
                    index = index.get('index', 0)
                self.result = {'name': char_name, 'index': index}
            else:
                return
        else:
            self.result = {'name': char_name, 'index': 0}
            self.progress_data[char_name] = 0
            save_json_data(AppConfig.PROGRESS_JSON_PATH, self.progress_data)
            logging.info(f"새 캐릭터 생성: {char_name}")
        
        self.destroy()

    def _select_char(self):
        selected_indices = self.listbox.curselection()
        if not selected_indices:
            messagebox.showwarning("선택 오류", "캐릭터를 선택해주세요.")
            return
        
        char_name = self.char_list[selected_indices[0]]
        progress = self.progress_data[char_name]
        index = progress if isinstance(progress, int) else progress.get('index', 0)
        self.result = {'name': char_name, 'index': index}
        self.destroy()

    def _delete_char(self):
        selected_indices = self.listbox.curselection()
        if not selected_indices:
            messagebox.showwarning("선택 오류", "삭제할 캐릭터를 선택해주세요.")
            return
        
        char_name = self.char_list[selected_indices[0]]
        if messagebox.askyesno("삭제 확인", f"'{char_name}' 캐릭터의 진행도를 삭제하시겠습니까?"):
            del self.progress_data[char_name]
            save_json_data(AppConfig.PROGRESS_JSON_PATH, self.progress_data)
            logging.info(f"캐릭터 삭제: {char_name}")
            self._refresh_list()

    def _on_double_click(self, event):
        if self.char_list:  # 리스트가 비어있지 않을 때만
            self._select_char()

    def _cancel(self):
        self.result = None
        self.destroy()

class ProgressEditor(tk.Toplevel):
    """진행도를 편집하는 창"""
    def __init__(self, parent, guide_data, current_index):
        super().__init__(parent)
        self.title("진행도 편집")
        self.geometry("600x500+400+400")
        self.grab_set()

        self.guide_data = guide_data
        self.result = None

        # 상단 안내
        header_frame = ttk.Frame(self, padding=10)
        header_frame.pack(fill="x")
        ttk.Label(header_frame, text="📍 현재 진행 위치를 선택하세요",
                 font=("Malgun Gothic", 11, "bold"),
                 foreground='#FFFFFF', background='#333333').pack() # 글자색과 배경색 지정
        
        # 창 배경색 설정
        self.config(bg='#333333')
        header_frame.config(style='TFrame')
        style = ttk.Style(self)
        style.configure('TFrame', background='#333333')
        # 리스트 프레임
        list_frame = ttk.Frame(self, padding=(10, 0, 10, 10))
        list_frame.pack(fill="both", expand=True)

        self.listbox = tk.Listbox(list_frame, font=("Malgun Gothic", 10), 
                                 selectmode='single', borderwidth=1, relief="solid")
        self.listbox.pack(side="left", fill="both", expand=True)
        
        scrollbar = ttk.Scrollbar(list_frame, orient="vertical", command=self.listbox.yview)
        scrollbar.pack(side="right", fill="y")
        self.listbox.config(yscrollcommand=scrollbar.set)
        
        self._populate_list()
        self._center_and_highlight(current_index)

        # 버튼 프레임
        btn_frame = ttk.Frame(self, padding=(10, 0, 10, 10))
        btn_frame.pack(fill="x")
        ttk.Button(btn_frame, text="✓ 적용", command=self.apply).pack(side="left", expand=True, fill="x", padx=2)
        ttk.Button(btn_frame, text="✗ 취소", command=self.destroy).pack(side="left", expand=True, fill="x", padx=2)
        
        self.listbox.bind('<Double-Button-1>', lambda e: self.apply())

    def _populate_list(self):
        for i, row in enumerate(self.guide_data):
            act = get_act_number(row.get('id', ''))
            area = row.get('area_name', '알 수 없음')
            quest = row.get('quest', '')
            self.listbox.insert(tk.END, f"{i:03d}: [액트 {act} - {area}] {quest}")

    def _center_and_highlight(self, index):
        self.listbox.selection_clear(0, tk.END)
        self.listbox.selection_set(index)
        self.listbox.see(index)
        self.listbox.activate(index)

    def apply(self):
        selected_indices = self.listbox.curselection()
        if selected_indices:
            self.result = selected_indices[0]
        self.destroy()

class ActGuideApp:
    def __init__(self, root, log_file_path, selection):
        self.root = root
        self.log_file_path = log_file_path
        self.guide_data = self._load_guide_data()
        self.progress_data = load_json_data(AppConfig.PROGRESS_JSON_PATH)

        self.current_character = selection['name']
        self.progress_pointer = selection['index']
        
        self.update_queue = Queue()
        
        self._setup_ui()
        self._update_guide_display(self.progress_pointer)
        
        self.monitor_thread = threading.Thread(target=self._monitor_log_file, daemon=True)
        self.monitor_thread.start()
        
        self.root.after(AppConfig.QUEUE_CHECK_INTERVAL, self._process_queue)

    def _setup_ui(self):
        self.root.title("PoE 액트 가이드")
        self.root.geometry("420x200+100+100")
        self.root.overrideredirect(True)
        self.root.wm_attributes("-topmost", True)
        self.root.wm_attributes("-alpha", AppConfig.WINDOW_ALPHA)
        self.root.wm_attributes("-transparentcolor", "black")

        style = ttk.Style(self.root)
        style.theme_use('clam')
        style.configure("TFrame", background='#1a1a1a')
        style.configure("TLabel", background='#1a1a1a')
        style.configure("Char.TLabel", foreground="#00d4ff", font=("Segoe UI", 10, "bold"))
        style.configure("Loc.TLabel", foreground="#aaa", font=("Segoe UI", 10))
        style.configure("Header.TLabel", foreground="#fff", font=("Segoe UI", 9))
        style.configure("Current.TLabel", foreground="#ffeb3b", font=("Segoe UI", 11, "bold"))
        style.configure("Next.TLabel", foreground="#bbb", font=("Segoe UI", 10))
        style.configure("Edit.TButton", font=("Segoe UI", 8), padding=(5, 2))
        style.configure("TSizegrip", background='#1a1a1a')
        style.configure("TSeparator", background='#333')

        # --- 슬라이더 스타일 추가 ---
        style.configure("Dark.Horizontal.TScale",
                        background='#00d4ff',      # 슬라이더(손잡이) 색상
                        troughcolor='#555555',    # 슬라이더가 움직이는 trough(홈) 색상
                        bordercolor='#1a1a1a',     # 테두리 색 (배경과 동일하게 하여 없애기)
                        lightcolor='#1a1a1a',      # 밝은 테두리 색 (배경과 동일하게)
                        darkcolor='#1a1a1a'       # 어두운 테두리 색 (배경과 동일하게)
                       )
        
        self.char_var = tk.StringVar(value=f"⚔ {self.current_character}")
        self.current_location_var = tk.StringVar()
        self.current_quest_var = tk.StringVar()
        self.next_quest_var = tk.StringVar()

        self.main_frame = ttk.Frame(self.root, style="TFrame", padding=10)
        self.main_frame.pack(fill="both", expand=True)
        
        # 상단 바
        top_frame = ttk.Frame(self.main_frame, style="TFrame")
        top_frame.pack(fill="x")

        # 캐릭터명 라벨
        ttk.Label(top_frame, textvariable=self.char_var, style="Char.TLabel").pack(side="left")

        # 오른쪽 정렬용 프레임
        right_align_frame = ttk.Frame(top_frame, style="TFrame")
        right_align_frame.pack(side="right")

        # 진행도 편집 버튼
        ttk.Button(right_align_frame, text="진행도 편집", style="Edit.TButton", command=self.open_editor).pack(side="right", padx=(5, 0))
        
        # 투명도 조절 슬라이드
        self.alpha_slider = ttk.Scale(right_align_frame, from_=0.2, to=1.0, value=AppConfig.WINDOW_ALPHA,
                                      orient="horizontal", command=self._update_alpha,
                                      style="Dark.Horizontal.TScale")  # <-- 커스텀 스타일 적용
        self.alpha_slider.pack(side="right", padx=(5, 0))

        # 투명도 라벨
        ttk.Label(right_align_frame, text="투명도", style="Header.TLabel").pack(side="right")
        
        ttk.Separator(self.main_frame, orient='horizontal').pack(fill='x', pady=8)
        
        # 현재 위치
        ttk.Label(self.main_frame, textvariable=self.current_location_var, style="Loc.TLabel").pack(anchor='w', pady=(0, 5))
        
        # 퀘스트 정보
        quest_frame = ttk.Frame(self.main_frame, style="TFrame")
        quest_frame.pack(fill="both", expand=True)
        
        ttk.Label(quest_frame, text="▶ 현재:", style="Header.TLabel").grid(row=0, column=0, sticky='w', pady=2)
        self.current_quest_label = ttk.Label(quest_frame, textvariable=self.current_quest_var, 
                                            wraplength=350, justify='left', style="Current.TLabel")
        self.current_quest_label.grid(row=0, column=1, sticky='w', padx=(10, 0))
        
        ttk.Label(quest_frame, text="▷ 다음:", style="Header.TLabel").grid(row=1, column=0, sticky='nw', pady=(8, 2))
        self.next_quest_label = ttk.Label(quest_frame, textvariable=self.next_quest_var, 
                                         wraplength=350, justify='left', style="Next.TLabel")
        self.next_quest_label.grid(row=1, column=1, sticky='w', padx=(10, 0), pady=(8, 0))

        # 크기 조절 핸들
        sizegrip = ttk.Sizegrip(self.main_frame, style="TSizegrip")
        sizegrip.place(relx=1.0, rely=1.0, anchor="se")

        # 이벤트 바인딩
        # 드래그로 창을 이동시킬 위젯들의 리스트
        # 버튼을 제외한 대부분의 위젯을 포함시켜 어디를 클릭해도 드래그가 가능하게 함
        draggable_widgets = [
            self.main_frame, top_frame,
            top_frame.winfo_children()[0],  # 캐릭터명 라벨
            self.main_frame.winfo_children()[1], # 구분선
            self.main_frame.winfo_children()[2], # 현재 위치 라벨
            quest_frame,
            quest_frame.winfo_children()[0], # "▶ 현재:" 라벨
            self.current_quest_label,
            quest_frame.winfo_children()[2], # "▷ 다음:" 라벨
            self.next_quest_label
        ]

        # 리스트에 있는 모든 위젯에 드래그 이벤트 바인딩
        for widget in draggable_widgets:
            widget.bind("<Button-1>", self._start_move)
            widget.bind("<ButtonRelease-1>", self._stop_move)
            widget.bind("<B1-Motion>", self._on_move)

        self.main_frame.bind("<Configure>", self._on_resize)
        self.root.bind("<Button-3>", self._show_context_menu)

    def _on_resize(self, event):
        new_width = self.main_frame.winfo_width() - 80
        self.current_quest_label.config(wraplength=new_width)
        self.next_quest_label.config(wraplength=new_width)

    def _show_context_menu(self, event):
        context_menu = tk.Menu(self.root, tearoff=0)
        context_menu.add_command(label="📝 진행도 편집", command=self.open_editor)
        context_menu.add_separator()
        context_menu.add_command(label="🔧 가이드 수정", command=self._open_csv_for_editing)
        context_menu.add_command(label="🔄 새로고침", command=self._reload_guide_data)
        context_menu.add_separator()
        context_menu.add_command(label="❌ 종료", command=self.root.destroy)
        context_menu.tk_popup(event.x_root, event.y_root)

    def _open_csv_for_editing(self):
        """기본 편집기로 act_guide.csv 파일을 엽니다."""
        try:
            os.startfile(AppConfig.GUIDE_CSV_PATH)
            messagebox.showinfo("안내", f"'{AppConfig.GUIDE_CSV_PATH}' 파일을 엽니다.\n\n수정 후 저장하고, 우클릭 메뉴에서 '가이드 새로고침'을 선택해주세요.")
        except FileNotFoundError:
            messagebox.showerror("오류", f"'{AppConfig.GUIDE_CSV_PATH}' 파일을 찾을 수 없습니다.")
        except Exception as e:
            messagebox.showerror("오류", f"파일을 여는 중 오류가 발생했습니다: {e}")

    def _reload_guide_data(self):
        """CSV 가이드 파일을 다시 로드하여 앱에 적용합니다."""
        logging.info("가이드 파일 새로고침 시도...")
        new_guide_data = self._load_guide_data()
        if not new_guide_data:
            messagebox.showwarning("새로고침 실패", "가이드 파일을 불러오는 데 실패했습니다.\n파일 형식이나 내용에 문제가 없는지 확인해주세요.")
            return

        self.guide_data = new_guide_data
        
        # 현재 진행도가 새 가이드의 범위를 벗어나는지 확인
        if self.progress_pointer >= len(self.guide_data):
            self.progress_pointer = len(self.guide_data) - 1
            logging.warning(f"진행도가 가이드 범위를 초과하여 마지막 단계({self.progress_pointer})로 조정되었습니다.")

        self._update_guide_display(self.progress_pointer)
        messagebox.showinfo("성공", "가이드가 성공적으로 새로고침되었습니다.")
        logging.info("가이드 파일 새로고침 완료.")

    def _update_alpha(self, value):
        """슬라이더 값에 따라 창의 투명도를 업데이트"""
        alpha_value = float(value)
        self.root.wm_attributes("-alpha", alpha_value)

    def open_editor(self):
        editor = ProgressEditor(self.root, self.guide_data, self.progress_pointer)
        self.root.wait_window(editor)
        if editor.result is not None and editor.result != self.progress_pointer:
            logging.info(f"진행도 수동 편집: {self.progress_pointer} -> {editor.result}")
            self.progress_pointer = editor.result
            self._save_progress()
            self._update_guide_display(self.progress_pointer)

    def _load_guide_data(self):
        if not os.path.exists(AppConfig.GUIDE_CSV_PATH):
            return []
        try:
            with open(AppConfig.GUIDE_CSV_PATH, 'r', encoding='utf-8') as f:
                return list(csv.DictReader(f))
        except Exception:
            logging.error("가이드 파일 로드 오류.", exc_info=True)
            return []

    def _save_progress(self):
        self.progress_data[self.current_character] = self.progress_pointer
        save_json_data(AppConfig.PROGRESS_JSON_PATH, self.progress_data)

    def _update_guide_display(self, display_index, current_area_name=None):
        if not (0 <= display_index < len(self.guide_data)):
            return

        current_quest_row = self.guide_data[display_index]
        act_num = get_act_number(current_quest_row.get('id', ''))
        self.current_quest_var.set(f"{current_quest_row['quest']}")

        if display_index + 1 < len(self.guide_data):
            next_quest_row = self.guide_data[display_index + 1]
            self.next_quest_var.set(f"({next_quest_row['area_name']}) {next_quest_row['quest']}")
        else:
            self.next_quest_var.set("🎉 모든 액트 완료!")

        if current_area_name:
            self.current_location_var.set(f"📍 액트 {act_num} - {current_area_name}")
        else:
            self.current_location_var.set(f"📍 액트 {act_num} - {current_quest_row['area_name']}")

    def _parse_line(self, line):
        patterns = [
            ('id', re.search(r'Generating level \d+ area "(.+?)"', line)),
            ('name', re.search(r'\]\s*:\s*(.+?)에 진입했습니다', line)),
        ]
        for log_type, match in patterns:
            if match:
                return log_type, match.group(1).strip()
        return None, None

    def _handle_area_entry(self, log_type, value):
        update_payload = {'type': 'area_update', 'area_name': value}

        next_step_index = self.progress_pointer + 1
        if next_step_index >= len(self.guide_data):
            self.update_queue.put(update_payload)
            return

        target_step = self.guide_data[next_step_index]
        
        is_id_match = (log_type == 'id' and value == target_step['id'])
        is_name_match = (log_type == 'name' and 
                        value == target_step['area_name'].strip() and 
                        self.guide_data[self.progress_pointer]['id'] != target_step['id'])

        if is_id_match or is_name_match:
            self.progress_pointer = next_step_index
            logging.info(f"진행도 상승! -> {self.progress_pointer}. {target_step['area_name']}")
            self._save_progress()
            update_payload['progress_to'] = self.progress_pointer

        self.update_queue.put(update_payload)

    def _monitor_log_file(self):
        logging.info("로그 모니터링 시작.")
        try:
            with open(self.log_file_path, 'r', encoding='utf-8', errors='ignore') as f:
                f.seek(0, 2)
                while True:
                    line = f.readline()
                    if not line:
                        time.sleep(AppConfig.POLL_INTERVAL)
                        continue
                    
                    log_type, value = self._parse_line(line)
                    if log_type in ['id', 'name']:
                        self._handle_area_entry(log_type, value)

        except Exception as e:
            logging.error(f"모니터링 중 오류: {e}", exc_info=True)
            self.update_queue.put({'type': 'error', 'message': '로그 파일 모니터링 중단'})

    def _process_queue(self):
        try:
            while not self.update_queue.empty():
                task = self.update_queue.get_nowait()
                task_type = task.get('type')

                if task_type == 'area_update':
                    new_progress = task.get('progress_to')
                    area_name_from_log = task.get('area_name')
                    
                    current_area_name = area_name_from_log
                    for row in self.guide_data:
                        if row['id'] == area_name_from_log:
                            current_area_name = row['area_name']
                            break
                    
                    if new_progress is not None:
                        self.progress_pointer = new_progress
                        self._update_guide_display(self.progress_pointer, current_area_name)
                    else:
                        act_num = get_act_number(self.guide_data[self.progress_pointer].get('id', ''))
                        self.current_location_var.set(f"📍 액트 {act_num} - {current_area_name}")

                elif task_type == 'error':
                    messagebox.showerror("오류", task['message'])

        finally:
            self.root.after(AppConfig.QUEUE_CHECK_INTERVAL, self._process_queue)

    def _start_move(self, event):
        self._x, self._y = event.x, event.y
    def _stop_move(self, event):
        self._x, self._y = None, None
    def _on_move(self, event):
        if self._x is not None and self._y is not None:
            dx = event.x - self._x
            dy = event.y - self._y
            x = self.root.winfo_x() + dx
            y = self.root.winfo_y() + dy
            self.root.geometry(f"+{x}+{y}")

def main():
    logging.info("="*20 + " 프로그램 시작 " + "="*20)
    root = tk.Tk()
    root.withdraw()
    
    if not os.path.exists(AppConfig.GUIDE_CSV_PATH):
        messagebox.showerror("치명적 오류", f"'{AppConfig.GUIDE_CSV_PATH}'를 찾을 수 없습니다.")
        return

    # KakaoClient.txt 파일 선택 안내
    message = (
        "Path of Exile 로그 파일(KakaoClient.txt)을 선택하세요.\n\n"
        f"일반적인 경로: {AppConfig.DEFAULT_LOG_PATH}\n\n"
        "다른 곳에 설치하셨다면 해당 경로에서 찾아주세요."
    )
    messagebox.showinfo("로그 파일 선택", message)

    # 기본 경로가 존재하면 해당 디렉토리에서 시작
    initial_dir = os.path.dirname(AppConfig.DEFAULT_LOG_PATH) if os.path.exists(os.path.dirname(AppConfig.DEFAULT_LOG_PATH)) else None
    
    log_file_path = filedialog.askopenfilename(
        title="KakaoClient.txt 파일을 선택하세요",
        initialdir=initial_dir,
        filetypes=(("로그 파일", "KakaoClient.txt"), ("텍스트 파일", "*.txt"), ("모든 파일", "*.*"))
    )
    
    if not log_file_path:
        logging.warning("사용자가 로그 파일 선택을 취소했습니다.")
        return

    selector = CharacterSelector(root)
    root.wait_window(selector)
    
    if selector.result:
        root.deiconify()
        app = ActGuideApp(root, log_file_path, selector.result)
        root.mainloop()
        logging.info("프로그램을 정상적으로 종료했습니다.")
    else:
        logging.info("캐릭터 선택을 취소했습니다.")
    
    logging.info("="*20 + " 프로그램 종료 " + "="*20)

if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        error_message = traceback.format_exc()
        logging.critical("처리되지 않은 치명적인 오류 발생:\n" + error_message)
        with open(AppConfig.ERROR_LOG_FILE, "w", encoding="utf-8") as f:
            f.write(f"프로그램 실행 중 심각한 오류가 발생했습니다:\n\n{error_message}")
        messagebox.showerror("프로그램 오류", f"처리되지 않은 오류가 발생했습니다.\n'{AppConfig.ERROR_LOG_FILE}' 파일을 확인해주세요.")