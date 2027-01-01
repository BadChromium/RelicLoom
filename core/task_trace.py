"""只描述程序自己的输入和已有判据。不监听键盘、不取图、不参与操作判定。"""
from collections import deque
from contextlib import contextmanager
from functools import wraps
import sys
from time import perf_counter


def _optional(method):
    """诊断缺失可以标记，但不得干扰原本的输入、复核或停止。"""
    @wraps(method)
    def record(self, *args, **kwargs):
        try:
            return method(self, *args, **kwargs)
        except Exception:
            self.lost += 1
    return record


@contextmanager
def trace_input(log, key, *, kind='按键'):
    """只包围程序现有的一次输入调用，记录接口结果而不是推断游戏已响应。"""
    trace = getattr(log, 'trace', None)
    if not isinstance(trace, TaskTrace):
        yield
        return
    trace.begin_input(key, log.stage, log.frame, kind)
    try:
        yield
    except Exception as exc:
        trace.end_input(type(exc).__name__)
        raise
    else:
        trace.end_input()


class TaskTrace:
    def __init__(self):
        self.start = perf_counter()
        self.events = deque(maxlen=128)
        self.items = deque(maxlen=2000)
        self.item_count = 0
        self.lost = self.sequence = self.captures = self.inputs = 0
        self.before = self.first = None
        self.waiting_first = False
        self.input_frame = 0
        self.client = '客户区未绑定'
        self.options = ''
        self.size = None
        self.current = None
        self.last_input = self.last_check = ''
        self.positions = {}
        self.selected = None
        self.sent_at = self.returned_at = None

    @_optional
    def bind(self, owner, rect):
        w, h = self.size = rect[2:]
        start = '自动启动' if owner.started_game else '连接已有游戏'
        self.client = (f'{start}，客户区={w}×{h}，识别缩放={owner.scale_x:.3f}×{owner.scale_y:.3f}'
                       f'，相对亮度={"开" if owner.settings.get("experimental_relative_brightness") else "关"}')
        # 只查询已验证的游戏窗口；不枚举显示器、不记录进程名和窗口标题。
        try:
            import ctypes
            dpi = ctypes.windll.user32.GetDpiForWindow(ctypes.c_void_p(owner.game_window._hWnd))
            if dpi > 0:
                self.client += f'，窗口 DPI={dpi}'
        except (AttributeError, OSError, TypeError):
            pass

    @_optional
    def event(self, text):
        self.sequence += 1
        at = (perf_counter() - self.start) * 1000
        frame = f'帧{self.current}' if self.current else '无有效帧'
        self.events.append(f'[{self.sequence} +{at:.1f}ms {frame}] {text[:480]}')

    @_optional
    def capture(self, image, started, photos):
        self.captures += 1
        self.current = self.captures
        self.size = image.shape[1], image.shape[0]
        if self.waiting_first:
            self.waiting_first = False
            if photos and image.nbytes <= 25 * 1024 * 1024:
                self.first = self.current, image
        elapsed = f' 耗时={(perf_counter() - started) * 1000:.1f}ms' if started is not None else ''
        self.event('客户区取图通过' + elapsed)

    @_optional
    def invalidate(self, reason):
        self.current = self.before = self.first = None
        self.waiting_first = False
        self.event(reason)

    @_optional
    def begin_input(self, key, stage, frame, kind):
        consecutive = self.inputs > 0 and self.captures == self.input_frame
        self.inputs += 1
        self.last_check = ''
        self.returned_at = None
        self.input_frame = self.captures
        self.before = self.first = None
        self.waiting_first = True
        # ImageGrab 每次生成独立数组。额外只引用两帧，超过 4K 的帧不作回溯。
        if consecutive:
            origin = '连续输入间无新画面'
        else:
            origin = f'帧{self.current}' if self.current else '无有效帧'
            if frame is not None and frame[1].nbytes <= 25 * 1024 * 1024:
                self.before = self.current, frame[1]
        self.last_input = f'动作 A{self.inputs} {stage} {kind}={key} 操作前={origin}'
        self.event('调用 ' + self.last_input)
        self.sent_at = perf_counter()

    @_optional
    def end_input(self, error=None):
        self.returned_at = perf_counter()
        status = f'接口失败或未确认（{error}）' if error else '接口返回正常'
        duration = (self.returned_at - self.sent_at) * 1000
        self.last_input += f' {status} 耗时={duration:.1f}ms'
        self.event(f'返回 A{self.inputs} {status} 耗时={duration:.1f}ms')

    def _cell(self, box):
        # 仅作人读标注：格号为可见屏幕坐标，不是滚动后的库存序号。
        if box is None:
            return '未检出'
        x, y, w, h = box
        cx = (x + w / 2) * 1920 / self.size[0]
        cy = (y + h / 2) * 1080 / self.size[1]
        col, row = (cx - 974) / 110, (cy - 256) / 106
        if (0 <= round(col) < 8 and 0 <= round(row) < 5
                and abs(col - round(col)) <= 0.34 and abs(row - round(row)) <= 0.36):
            return f'R{round(row)+1}C{round(col)+1}'
        return '格外'

    @_optional
    def check(self, index, attempt, limit, navigation, check, box, result):
        age = (f' 自输入返回+{(perf_counter() - self.returned_at) * 1000:.1f}ms'
               if self.returned_at is not None else '')
        action = {'right': '右移', 'sale': '标记后自动推进'}.get(navigation.pending_action, '定位')
        text = f'#{index} 复核 {attempt}/{limit} {action}{age}'
        if attempt == 1 or not self.positions:
            self.index = index
            self.positions = dict.fromkeys(('原格', '目标格', '其他格', '未检出', '无图'), 0)
        position = '无图'
        if check is not None:
            expected, found = self._cell(check.box), self._cell(box)
            text += f' 预期={expected}{check.box} 实测={found}{box or ""}'
            if box is None:
                position = '未检出'
            elif found.startswith('R') and found == expected:
                position = '目标格'
            elif found.startswith('R') and found == self._cell(navigation.previous_box):
                position = '原格'
                text += ' 仍在原格'
            else:
                position = '其他格'
            if navigation.pending_action:
                text += (f' 差值(详情/大图/待售区/格内)={check.detail_change:.2f}/'
                         f'{check.detail_icon_change:.2f}/{check.sale_change:.2f}/{check.card_change:.2f}')
        self.positions[position] += 1
        self.last_check = f'{text} {result}'
        self.event(self.last_check)

    @_optional
    def poll(self, screen, attempt, status, *, page=None):
        """只解释本轮本来就读过的数字；不调用 text/menu，不写入任意 OCR 原文。"""
        fields = [f'只读核对 {attempt} {status}']
        if page is not None:
            fields.append(f'菜单={page}')
        cached = getattr(screen, '_texts', {})
        if cached:
            for label, box in (('筛选', screen.COUNT_REGION), ('总数', screen.TOTAL_REGION),
                               ('待售主框', screen.AMOUNT), ('商店余额', screen.MERCHANT_BALANCE),
                               ('持有', (375, 332, 542, 377)), ('预计持有', (366, 434, 542, 480))):
                if box in cached:
                    value = cached[box]
                    if not value or len(value) > 11 or not value.removeprefix('+').isdecimal():
                        value = '空白' if not value else '非预期格式'
                    fields.append(f'{label}={value}')
        self.event(' '.join(fields))

    @_optional
    def item(self, index, observation, match, action, reason=''):
        """只留扫描时的判据，不复制整个预设库，不把筛选或按键当成成交。"""
        parts = [f'#{index} {action}']
        if self.selected and self.selected[0] == index:
            parts.append(self.selected[1])
        failed = (observation or {}).get('correction_failed_affixes')
        if failed:
            parts.append(f'纠错失败={len(failed)}')  # 不写入未校正的原始 OCR 文本。
        causes = (match.candidate_failure_reasons + match.uncertainty_reasons) if match else []
        if reason and reason != '；'.join(causes):
            parts.append(str(reason)[:100])
        if match:
            if not match.destructive_action_allowed:
                parts.append('禁止破坏性操作')
            if match.pair_reason and match.pair_reason != reason:
                parts.append(match.pair_reason)
            candidate = match.best_match or match.candidate_match
            if candidate:
                parts.append(f'候选={candidate.preset_name} 有效={candidate.effective_count}')
                if candidate.matched_affixes:
                    parts.append('命中=' + '、'.join(candidate.matched_affixes))
            parts.extend(causes)
        effects = []
        for a in ((observation or {}).get('affixes') or [])[:6]:
            line = a.get('source_line')
            prefix = f'行{line+1}' if type(line) is int and 0 <= line < 6 else ''
            sign = '+' if a.get('is_positive') else '-'
            score = a.get('similarity')
            suffix = f'({score:.2f})' if isinstance(score, (float, int)) else ''
            effects.append(f'{prefix}{sign}{a.get("cleaned_text", "")[:72]}{suffix}')
        if effects:
            parts.insert(1, ' '.join(effects))
        self.items.append('｜'.join(parts)[:1024])
        self.item_count += 1

    def report(self):
        runtime = 'EXE' if getattr(sys, 'frozen', False) else 'Python'
        system = f'Windows build {sys.getwindowsversion().build}' if sys.platform == 'win32' else sys.platform
        rows = [f'运行环境：{system}，{runtime}，{self.client}', self.options]
        if self.last_input:
            rows.append(f'本轮输入 {self.inputs} 次，最后输入：{self.last_input}。接口返回不代表游戏已响应。')
            if self.current is None or self.captures == self.input_frame:
                rows.append('最后一次输入后无有效的新画面，不能根据输入前的截图判断结果。')
        if self.last_check:
            counts = '，'.join(f'{k}={v}' for k, v in self.positions.items())
            rows.append(f'复核汇总 #{self.index}：{sum(self.positions.values())} 次（只统计观察到的格子），{counts}')
            rows.append('最后一次遗物复核：' + self.last_check)
        if self.lost:
            rows.append(f'有 {self.lost} 条诊断信息未能记录。')
        if self.events:
            rows.append('\n动作与画面（最近记录，+为任务开始后毫秒，R行C列，框为客户区 x,y,宽,高）：')
            rows.extend(self.events)
        return rows

    def clear(self):
        self.events.clear()
        self.items.clear()
        self.before = self.first = None
