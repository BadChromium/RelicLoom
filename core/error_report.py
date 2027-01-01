"""仓库和商店的任务级错误报告。不另行截图，也不连接网络。"""
from collections import deque
from datetime import datetime
from pathlib import Path
from secrets import token_hex
import re

from core import __version__
from core.task_trace import TaskTrace
from core.utils import log_debug, path, storage


REPORT_PREFIX = '错误报告（点击打开文件夹）：'


def _root():
    root = path.get_app_root().resolve() / 'logs' / 'errors'
    if root.resolve() != root:
        raise OSError('错误报告目录被重定向')
    return root


def report_folder(name):
    """从应用生成的短标识重新定位目录，不把日志中的任意路径传给系统。"""
    if not re.fullmatch(r'[0-9]{8}-[0-9]{6}-(?:repo|shop)-[0-9a-f]{8}', name):
        return None
    try:
        folder = _root() / name
        if folder.resolve(strict=True) == folder and folder.is_dir():
            return folder
    except (OSError, RuntimeError):
        pass
    return None


def export_report(name):
    """仅在用户点击时，把这一份报告的固定文件打包到原目录，不递归、不上传。"""
    import os
    import stat
    from zipfile import ZipFile, ZIP_DEFLATED, ZIP_STORED

    folder = report_folder(name)
    if folder is None:
        raise ValueError('报告目录不可用')
    target = folder / f'RelicLoom-{name}-{token_hex(3)}.zip'
    # 独占创建。其他 ZIP、用户自行放入的截图、子目录等均不加入。
    stream = target.open('xb')
    try:
        with stream, ZipFile(stream, 'w') as archive:
            photos = set()
            for file in ('error.log', 'game.png', 'before.png', 'first.png'):
                entry = folder / file
                try:
                    info = entry.lstat()
                except FileNotFoundError:
                    if file == 'error.log':
                        raise
                    continue
                image = file.endswith('.png')
                limit = (100 if image else 10) * 1024 * 1024
                if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > limit
                        or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
                        or entry.resolve(strict=True) != entry):
                    raise ValueError('报告文件异常')
                if image and file not in photos:
                    continue  # 即使同名，也不加入本次报告未保存的图片。
                with entry.open('rb') as source:
                    if not os.path.samestat(info, os.fstat(source.fileno())):
                        raise ValueError('报告文件被替换')
                    content = source.read(info.st_size + 1)
                if len(content) != info.st_size or (image and not content.startswith(b'\x89PNG\r\n\x1a\n')):
                    raise ValueError('报告文件不完整')
                if not image:
                    # 仅解析程序写入的附件清单；清单不能扩展上面的固定文件范围。
                    for line in content[:8192].decode('utf-8', errors='replace').splitlines():
                        if line.startswith('附图文件：'):
                            photos.update(line.removeprefix('附图文件：').split())
                            break
                archive.writestr(file, content, ZIP_STORED if image else ZIP_DEFLATED)
    except Exception:
        target.unlink(missing_ok=True)
        raise
    return target


def _clean(value):
    # 不带出日志中的安装路径、存档路径和长账号编号。不要转储设置或局部变量。
    text = ' '.join(str(value).splitlines())
    text = re.sub(r'(?:[a-zA-Z]:[\\/]|\\\\).*', '[已隐藏路径]', text)
    return re.sub(r'\d{16,}', '[已隐藏编号]', text)


class TaskLog:
    """每次任务独立，正常路径只保留近期诊断和已校验的客户区画面。"""

    def __init__(self, task, mode, action, settings, callback):
        self.callback = callback
        self.task = task
        modes = {'normal': '普通', 'deepnight': '深夜'}
        actions = {'sell': '售出', 'favorite': '收藏', 'new': '新版原石', 'old': '旧版原石'}
        self.mode = modes.get(mode, '未知') if isinstance(mode, str) else '未知'
        self.action = actions.get(action, '未知') if isinstance(action, str) else '未知'
        self.save_image = settings.get('error_screenshot', True) is True
        self.trace = TaskTrace()
        self.lines = deque(maxlen=150)
        self.frame = None
        self.stage = '启动和参数校验'
        self.finished = False

    def note(self, message, level='DEBUG'):
        self.lines.append((datetime.now(), level, str(message)[:1024]))

    def __call__(self, message, level='INFO'):
        self.note(message, level)
        if self.callback:
            self.callback(message, level)
        else:
            log_debug(f'[{level}] {message}')

    def exception(self, exc):
        locations = []
        tb = exc.__traceback__
        while tb:
            code = tb.tb_frame.f_code
            locations.append(f'{Path(code.co_filename).name}:{tb.tb_lineno} {code.co_name}')
            tb = tb.tb_next
        self.note(f'{type(exc).__name__}: ' + ' → '.join(locations[-8:]))

    def observe(self, image, started=None, reason='窗口或取图校验未通过'):
        self.frame = None
        if image is None:
            self.trace.invalidate(reason)
        else:
            self.trace.capture(image, started, self.save_image)
            if self.save_image:
                self.frame = (datetime.now(), image)

    @staticmethod
    def _save_png(folder, name, image):
        import cv2
        ok, png = cv2.imencode('.png', image)
        if not ok:
            raise OSError('PNG')
        storage.write_atomic(folder / name, png.tobytes())

    def _save_context(self, folder, image):
        """出错后才比较和编码，不重复保存相同的画面。"""
        import numpy as np
        saved = {'game.png': image}
        rows = []
        for name, role, frame in (('before.png', '输入前', self.trace.before),
                                  ('first.png', '返回后首帧', self.trace.first)):
            if frame is None:
                continue
            number, data = frame
            try:
                same = next((file for file, other in saved.items()
                             if data is other or np.array_equal(data, other)), None)
                if same:
                    status = f'与 {same} 相同，不重复保存'
                else:
                    self._save_png(folder, name, data)
                    saved[name] = data
                    status = name
            except Exception as exc:
                status = f'未能保存（{type(exc).__name__}）'
            rows.append(f'{role} 帧{number}：{status}')
        return rows, tuple(saved)

    def _write(self, summary):
        now = datetime.now()
        name = f'{now:%Y%m%d-%H%M%S}-{self.task}-{token_hex(4)}'
        folder = _root() / name
        title = '仓库清理' if self.task == 'repo' else '商店筛选'
        info = [f'Relic Loom v{__version__}  |  {now:%Y-%m-%d %H:%M:%S}',
                f'{title} · {self.mode} · {self.action}  |  阶段：{self.stage}', _clean(summary)]
        for level in ('ERROR', 'WARNING'):
            hint = next((msg for _, kind, msg in reversed(self.lines)
                         if kind == level and not msg.startswith('停止原因:')), None)
            if hint:
                info.append('停止线索：' + _clean(hint))
                break
        detail = [f'[{at:%H:%M:%S}.{at.microsecond // 1000:03d}] [{level}] {_clean(msg)}'
                  for at, level, msg in self.lines]

        try:
            evidence = [_clean(line) for line in self.trace.report() if line]
        except Exception:
            evidence = ['附加诊断不可用，以下为原始停止记录。']

        if self.trace.items:
            detail += ['', f'逐件记录（最近 {len(self.trace.items)}/{self.trace.item_count} 条，按扫描序号；'
                       '行号从 1 开始，括号为词条校正相似度，标记不代表已售）：']
            detail.extend(_clean(row) for row in self.trace.items)

        def write_log(status, files=()):
            attachments = '附图文件：' + (' '.join(files) if files else '无')
            text = '\n'.join([*info, attachments, status, *evidence, '', '本次任务的最近记录：', *detail, ''])
            try:
                storage.write_atomic(folder / 'error.log', text.encode('utf-8', errors='replace'))
            except OSError:
                try:
                    folder.rmdir()  # 只移除本次创建且未写入任何内容的空目录。
                except OSError:
                    pass
                raise

        folder.mkdir(parents=True)
        if self.frame is None:
            why = '未取得通过窗口校验的游戏画面' if self.save_image else '已关闭错误截图'
            write_log('未保存截图：' + why)
            return folder, f'{why}，仅保存错误日志。'
        at, image = self.frame
        h, w = image.shape[:2]
        # 先确保日志可写。截图编码失败或空间不足时，仍保留原始停止原因。
        status = f'最近有效帧 帧{self.trace.current}：{at:%H:%M:%S.%f}，{w}×{h}（见同目录 game.png，如有）'
        write_log(status)
        try:
            self._save_png(folder, 'game.png', image)
        except Exception as exc:
            why = f'游戏截图保存失败（{type(exc).__name__}）'
            try:
                write_log(why)
            except OSError:
                pass  # 先前原子写入的日志仍可读。
            return folder, f'{why}，仅保存错误日志。'
        try:
            context, saved = self._save_context(folder, image)
            write_log('\n'.join([status, *context]), saved)
        except Exception:
            # 主日志与最新截图已成功落盘，未能确认的附件不随 ZIP 导出。
            return folder, '已保存主日志和游戏截图，但补充记录写入失败，导出包不含截图。'
        return folder, None

    def finish(self, failed, summary):
        if self.finished:
            return
        self.finished = True
        try:
            if not failed:
                return
            try:
                folder, why = self._write(summary)
            except Exception as exc:
                self('错误报告保存失败，请检查程序目录写入权限和剩余空间。'
                     f'（{type(exc).__name__}）', 'WARNING')
                return
            if why:
                self(why, 'WARNING')
            else:
                self('已保存游戏截图和错误日志，分享前请检查画面及日志中的隐私信息。', 'INFO')
            self(REPORT_PREFIX + str(folder), 'INFO')
        except RuntimeError:
            # 退出时 Qt 信号源可能已经销毁，通知失败不能覆盖原本的停止原因。
            log_debug('错误报告通知未能送达界面')
        finally:
            self.frame = None
            self.lines.clear()
            self.trace.clear()
