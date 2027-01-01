"""日志面板组件 - 现代扁平化设计"""

import html
from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QTextBrowser, QTextEdit
from qfluentwidgets import isDarkTheme

from core.error_report import REPORT_PREFIX, export_report, report_folder

# 最大日志行数，防止长时间运行内存无限增长
MAX_LOG_LINES = 2000


class LoggerWidget(QTextBrowser):
    """日志显示面板 - 现代扁平化设计"""

    def __init__(self):
        super().__init__()
        self.setReadOnly(True)
        self.setOpenExternalLinks(False)
        self.setOpenLinks(False)
        self.anchorClicked.connect(self._open_report)
        self.setLineWrapMode(QTextEdit.LineWrapMode.WidgetWidth)  # 启用自动换行
        # 由 Qt 按文档段落裁剪，避免在每次追加时遍历行或在 clear() 后留下旧计数。
        self.document().setMaximumBlockCount(MAX_LOG_LINES)
        self._update_stylesheet()

    def _update_stylesheet(self):
        """根据主题更新样式"""
        if isDarkTheme():
            # 深色模式
            stylesheet = """
                QTextEdit {
                    background-color: #1e1e1e;
                    color: #e0e0e0;
                    border: 1px solid #3d3d3d;
                    border-radius: 8px;
                    padding: 12px;
                    font-family: 'Consolas', 'Monaco', 'Courier New', monospace;
                    font-size: 11pt;
                    line-height: 1.5;
                }
            """
        else:
            # 浅色模式
            stylesheet = """
                QTextEdit {
                    background-color: #ffffff;
                    color: #333333;
                    border: 1px solid #e8e8e8;
                    border-radius: 8px;
                    padding: 12px;
                    font-family: 'Consolas', 'Monaco', 'Courier New', monospace;
                    font-size: 11pt;
                    line-height: 1.5;
                }
            """
        self.setStyleSheet(stylesheet)

    def log(self, message: str, level: str = "INFO"):
        """添加日志"""
        color_map = {
            "INFO": "#0066cc",
            "SUCCESS": "#27ae60",
            "WARNING": "#f39c12",
            "ERROR": "#e74c3c",
            "DEBUG": "#95a5a6",
        }
        color = color_map.get(level, "#333333")
        timestamp = self._get_timestamp()

        # 使用 HTML 格式化日志（转义message中的特殊字符防止被当作HTML标签）
        safe_message = html.escape(message)
        if message.startswith(REPORT_PREFIX):
            location = message[len(REPORT_PREFIX):]
            folder = report_folder(Path(location).name)
            if folder and str(folder) == location:
                link_color = "#70ceff" if isDarkTheme() else "#0066aa"
                safe_message = (f'<a href="relic-report:{folder.name}" '
                                f'style="color: {link_color};">{safe_message}</a>　'
                                f'<a href="relic-export:{folder.name}" '
                                f'style="color: {link_color};">导出诊断包（ZIP）</a>')
        text_color = "#e0e0e0" if isDarkTheme() else "#333333"
        formatted_msg = f'<span style="color: {color}; font-weight: 500;">[{timestamp}]</span> <span style="color: {color};">[{html.escape(level)}]</span> <span style="color: {text_color};">{safe_message}</span>'
        self.append(formatted_msg)

    def _open_report(self, url: QUrl):
        if (url.scheme() not in ('relic-report', 'relic-export') or url.authority()
                or url.hasQuery() or url.hasFragment()):
            return
        folder = report_folder(url.path())
        if folder and url.scheme() == 'relic-export':
            try:
                archive = export_report(folder.name)
            except (OSError, ValueError, RuntimeError):
                self.log('导出诊断包失败，请检查报告文件、写入权限和剩余空间。', 'WARNING')
                return
            self.log(f'本地诊断包：{archive.name}。未上传，分享前请检查日志和所有截图。', 'INFO')
        if not folder or not QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder))):
            self.log('无法打开错误报告文件夹，请复制上方路径并检查文件夹是否仍存在。', 'WARNING')

    def _get_timestamp(self) -> str:
        """获取时间戳"""
        from datetime import datetime
        return datetime.now().strftime("%H:%M:%S")

    def clear_log(self):
        """清空日志"""
        self.clear()
