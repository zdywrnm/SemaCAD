from __future__ import annotations

import html
from pathlib import Path

import FreeCAD as App
import FreeCADGui as Gui
from PySide6 import QtCore, QtGui, QtWidgets


class HomePage(QtWidgets.QWidget):
    def __init__(self, controller, parent=None) -> None:
        super().__init__(parent)
        self.controller = controller
        self.setObjectName("SemaCADHome")
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(48, 40, 48, 40)
        root.setSpacing(24)

        eyebrow = QtWidgets.QLabel("semaCAD · 本地参数化建模")
        eyebrow.setObjectName("SemaEyebrow")
        title = QtWidgets.QLabel("从一个可编辑的零件开始")
        title.setObjectName("SemaHeroTitle")
        subtitle = QtWidgets.QLabel(
            "手工 CAD 与 Agent 使用同一个 FreeCAD App::Document。\n"
            "AI 变更会先试算和预览，只有你确认后才进入当前文档。"
        )
        subtitle.setObjectName("SemaHeroSubtitle")
        root.addWidget(eyebrow)
        root.addWidget(title)
        root.addWidget(subtitle)

        actions = QtWidgets.QHBoxLayout()
        new_button = QtWidgets.QPushButton("新建参数化零件")
        new_button.setObjectName("SemaPrimaryButton")
        new_button.clicked.connect(controller.new_document)
        open_button = QtWidgets.QPushButton("打开 FCStd")
        open_button.clicked.connect(controller.open_document)
        settings_button = QtWidgets.QPushButton("配置 DeepSeek API")
        settings_button.clicked.connect(controller.show_provider_settings)
        update_button = QtWidgets.QPushButton("检查新版本")
        update_button.setToolTip("仅在点击后打开 HTTPS 下载页；不后台检查或自动安装")
        update_button.clicked.connect(controller.open_update_page)
        actions.addWidget(new_button)
        actions.addWidget(open_button)
        actions.addWidget(settings_button)
        actions.addWidget(update_button)
        actions.addStretch(1)
        root.addLayout(actions)

        content = QtWidgets.QHBoxLayout()
        recent_group = QtWidgets.QGroupBox("最近文档")
        recent_layout = QtWidgets.QVBoxLayout(recent_group)
        recent_paths = self._recent_files()
        if not recent_paths:
            recent_layout.addWidget(QtWidgets.QLabel("还没有最近打开的 FCStd 文档。"))
        for path in recent_paths:
            button = QtWidgets.QPushButton(Path(path).name)
            button.setToolTip(path)
            button.setFlat(True)
            button.setProperty("semaRecent", True)
            button.clicked.connect(lambda checked=False, item=path: controller.open_recent(item))
            recent_layout.addWidget(button)
        recent_layout.addStretch(1)

        recovery_group = QtWidgets.QGroupBox("本地安全状态")
        recovery_layout = QtWidgets.QVBoxLayout(recovery_group)
        recovery_layout.addWidget(QtWidgets.QLabel("✓ 文档与几何计算留在本机"))
        recovery_layout.addWidget(QtWidgets.QLabel("✓ Agent 正式写入需要本地确认"))
        recovery_layout.addWidget(QtWidgets.QLabel("✓ 原文件不会被自动覆盖"))
        recovery_layout.addSpacing(8)
        advanced = QtWidgets.QPushButton("进入高级 CAD")
        advanced.clicked.connect(controller.activate_advanced_cad)
        recovery_layout.addWidget(advanced)
        recovery = QtWidgets.QPushButton("检查崩溃恢复")
        recovery.clicked.connect(controller.show_recovery_status)
        recovery_layout.addWidget(recovery)
        recovery_layout.addStretch(1)

        content.addWidget(recent_group, 1)
        content.addWidget(recovery_group, 1)
        root.addLayout(content, 1)

    @staticmethod
    def _recent_files() -> list[str]:
        group = App.ParamGet("User parameter:BaseApp/Preferences/RecentFiles")
        result: list[str] = []
        for index in range(10):
            path = group.GetString(f"MRU{index}", "")
            if path and Path(path).suffix.lower() == ".fcstd" and Path(path).is_file():
                result.append(path)
            if len(result) == 5:
                break
        return result


class AgentDock(QtWidgets.QDockWidget):
    def __init__(self, controller, parent=None) -> None:
        super().__init__("智能建模", parent)
        self.controller = controller
        self.setAllowedAreas(QtCore.Qt.LeftDockWidgetArea | QtCore.Qt.RightDockWidgetArea)
        self.setMinimumWidth(360)
        content = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(content)
        layout.setContentsMargins(14, 14, 14, 14)

        self.document_label = QtWidgets.QLabel("未打开文档")
        self.document_label.setObjectName("SemaDocumentStatus")
        privacy = QtWidgets.QLabel("发送范围：对象身份、已授权参数；不发送 FCStd/BRep/本地路径")
        privacy.setWordWrap(True)
        privacy.setObjectName("SemaPrivacyLabel")
        layout.addWidget(self.document_label)
        layout.addWidget(privacy)

        self.tabs = QtWidgets.QTabWidget()
        self.chat_log = QtWidgets.QTextBrowser()
        self.chat_log.setPlaceholderText("与 Agent 的澄清、计划和结果会显示在这里。")
        self.plan_view = QtWidgets.QTreeWidget()
        self.plan_view.setHeaderLabels(["步骤", "状态"])
        self.preview_view = QtWidgets.QTextBrowser()
        self.preview_view.setPlaceholderText("试算成功后显示特征差异、参数差异和几何预览。")
        self.diagnostics_view = QtWidgets.QTextBrowser()
        self.diagnostics_view.setPlaceholderText("重算、引用和验证诊断。")
        self.tabs.addTab(self.chat_log, "对话")
        self.tabs.addTab(self.plan_view, "计划")
        self.tabs.addTab(self.preview_view, "预览")
        self.tabs.addTab(self.diagnostics_view, "诊断")
        layout.addWidget(self.tabs, 1)

        self.prompt = QtWidgets.QPlainTextEdit()
        self.prompt.setPlaceholderText("例如：把 Pad 的高度改为 20 mm")
        self.prompt.setMaximumHeight(90)
        layout.addWidget(self.prompt)

        buttons = QtWidgets.QHBoxLayout()
        self.send_button = QtWidgets.QPushButton("生成计划")
        self.send_button.clicked.connect(self._submit)
        self.confirm_button = QtWidgets.QPushButton("确认写入当前文档")
        self.confirm_button.setObjectName("SemaConfirmButton")
        self.confirm_button.setEnabled(False)
        self.confirm_button.clicked.connect(lambda: self.controller.confirm_preview(self))
        buttons.addWidget(self.send_button)
        buttons.addWidget(self.confirm_button)
        layout.addLayout(buttons)
        self.setWidget(content)

    def refresh_document_state(self) -> None:
        doc = App.ActiveDocument
        if doc is None:
            self.document_label.setText("未打开文档 · Agent 只读")
            self.send_button.setEnabled(False)
        else:
            dirty = "有未保存更改" if getattr(doc, "Touched", False) else "当前文档"
            self.document_label.setText(f"{doc.Label} · {dirty}")
            self.send_button.setEnabled(True)

    def _submit(self) -> None:
        text = self.prompt.toPlainText().strip()
        if not text:
            return
        self.chat_log.append(f"<p><b>你</b><br>{html.escape(text)}</p>")
        self.prompt.clear()
        self.controller.request_plan(text, self)

    def set_busy(self, busy: bool, label: str = "正在生成…") -> None:
        self.send_button.setEnabled(not busy and App.ActiveDocument is not None)
        self.send_button.setText(label if busy else "生成计划")

    def show_error(self, message: str) -> None:
        escaped = html.escape(message)
        self.chat_log.append(f"<p><b>semaCAD</b><br><span style='color:#a33'>{escaped}</span></p>")
        self.diagnostics_view.append(escaped)

    def show_candidate_plan(self, plan, model: str) -> None:
        self.plan_view.clear()
        for operation in plan.proposed_operations:
            item = QtWidgets.QTreeWidgetItem([operation.kind, "待试算"])
            self.plan_view.addTopLevelItem(item)
        if plan.clarification_questions:
            questions = "<br>".join(html.escape(item) for item in plan.clarification_questions)
            self.chat_log.append(f"<p><b>semaCAD · {html.escape(model)}</b><br>{questions}</p>")
        else:
            self.chat_log.append(
                f"<p><b>semaCAD · {html.escape(model)}</b><br>{html.escape(plan.summary)}</p>"
            )
            self.preview_view.setText("候选计划已收到。正式预览仍需 Shadow Worker 验证，当前不会写入文档。")
        self.confirm_button.setEnabled(False)

    def show_preview(self, preview) -> None:
        lines = ["<h3>本地 Shadow Worker 试算通过</h3>"]
        if preview.feature_diff:
            lines.append("<b>特征变化</b><ul>")
            for item in preview.feature_diff:
                lines.append(
                    "<li>" + html.escape(f"{item.get('change')}: {item.get('name')} ({item.get('typeId')})") + "</li>"
                )
            lines.append("</ul>")
        if preview.parameter_diff:
            lines.append("<b>参数变化</b><ul>")
            for item in preview.parameter_diff:
                lines.append(
                    "<li>"
                    + html.escape(
                        f"{item.get('object')}.{item.get('property')}: {item.get('before')} → {item.get('after')}"
                    )
                    + "</li>"
                )
            lines.append("</ul>")
        lines.append("<p>确认凭证只会在你点击下方按钮后生成，并在 60 秒内一次性使用。</p>")
        self.preview_view.setHtml("".join(lines))
        self.tabs.setCurrentWidget(self.preview_view)
        self.confirm_button.setEnabled(True)

    def show_commit_result(self, message: str, success: bool) -> None:
        color = "#176b5b" if success else "#a33"
        self.chat_log.append(
            f"<p><b>semaCAD</b><br><span style='color:{color}'>{html.escape(message)}</span></p>"
        )
        self.refresh_document_state()


class ProviderSettingsDialog(QtWidgets.QDialog):
    def __init__(self, controller, parent=None) -> None:
        super().__init__(parent)
        self.controller = controller
        self.setWindowTitle("模型 API 设置")
        self.setModal(True)
        self.resize(500, 300)
        layout = QtWidgets.QVBoxLayout(self)
        description = QtWidgets.QLabel(
            "DeepSeek 是首个正式 Provider。API Key 必须写入 macOS 钥匙串，不能保存在 FCStd、偏好文件或日志中。"
        )
        description.setWordWrap(True)
        layout.addWidget(description)
        form = QtWidgets.QFormLayout()
        self.provider = QtWidgets.QComboBox()
        self.provider.addItem("DeepSeek（正式）", "deepseek")
        self.provider.addItem("OpenAI（预览，未验证）", "openai")
        self.provider.addItem("Anthropic（预览，未验证）", "anthropic")
        self.key = QtWidgets.QLineEdit()
        self.key.setEchoMode(QtWidgets.QLineEdit.Password)
        self.key.setPlaceholderText("输入后写入钥匙串；界面不会再次显示明文")
        form.addRow("Provider", self.provider)
        form.addRow("API Key", self.key)
        layout.addLayout(form)
        self.note = QtWidgets.QLabel("API Key 不会写入偏好文件、FCStd 或日志。")
        self.note.setObjectName("SemaPrivacyLabel")
        self.note.setWordWrap(True)
        layout.addWidget(self.note)
        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Save | QtWidgets.QDialogButtonBox.Close
        )
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _save(self) -> None:
        provider = str(self.provider.currentData())
        secret = self.key.text()
        if provider != "deepseek":
            self.note.setText("该 Provider 目前仅有 mock/契约适配器，禁止发送真实网络请求。")
            return
        if not secret:
            self.note.setText("请输入 DeepSeek API Key。")
            return
        self.key.setEnabled(False)
        self.note.setText("正在写入 macOS 钥匙串…")
        self.controller.runtime_request(
            "credential.put",
            {"provider": provider, "secret": secret},
            self._saved,
            self._failed,
        )

    def _saved(self, result: dict) -> None:
        self.key.clear()
        self.key.setEnabled(True)
        self.note.setText("DeepSeek API Key 已写入 macOS 钥匙串。")

    def _failed(self, message: str) -> None:
        self.key.setEnabled(True)
        self.note.setText("写入失败：" + message)
