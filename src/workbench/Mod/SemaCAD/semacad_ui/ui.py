from __future__ import annotations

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
        update_button.setToolTip("使用 Sparkle 检查签名 Beta feed；下载、安装和重启均需确认")
        update_button.clicked.connect(controller.check_for_updates)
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


class _TimelineAdapter:
    def __init__(self, dock: "AgentDock") -> None:
        self.dock = dock

    def append(self, message: str) -> None:
        self.dock.append_timeline("诊断", message, kind="diagnostic")


class _ReasoningSlider(QtWidgets.QSlider):
    """Three-state slider with subtle in-track detent markers."""

    def __init__(self, parent=None) -> None:
        super().__init__(QtCore.Qt.Horizontal, parent)
        self.setFixedHeight(32)

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        option = QtWidgets.QStyleOptionSlider()
        self.initStyleOption(option)
        style = self.style()
        groove = style.subControlRect(
            QtWidgets.QStyle.CC_Slider,
            option,
            QtWidgets.QStyle.SC_SliderGroove,
            self,
        )
        handle = style.subControlRect(
            QtWidgets.QStyle.CC_Slider,
            option,
            QtWidgets.QStyle.SC_SliderHandle,
            self,
        )
        if self.maximum() <= self.minimum():
            return
        start = handle.width() / 2.0
        end = self.width() - handle.width() / 2.0
        y = float(groove.center().y())
        current_fraction = (self.value() - self.minimum()) / (
            self.maximum() - self.minimum()
        )
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.Antialiasing)
        painter.setPen(QtCore.Qt.NoPen)
        for marker in range(5):
            fraction = marker / 4.0
            x = start + (end - start) * fraction
            if abs(x - handle.center().x()) <= handle.width() / 2.0:
                continue
            role = QtGui.QPalette.Base if fraction <= current_fraction else QtGui.QPalette.Mid
            color = self.palette().color(role)
            color.setAlpha(155)
            painter.setBrush(color)
            painter.drawEllipse(QtCore.QPointF(x, y), 2.2, 2.2)
        painter.end()


class _ReasoningPopover(QtWidgets.QFrame):
    effortChanged = QtCore.Signal(str)
    _EFFORTS = (("低", "low"), ("高", "high"), ("最大", "max"))

    def __init__(self, anchor: QtWidgets.QWidget) -> None:
        super().__init__(anchor, QtCore.Qt.Popup | QtCore.Qt.FramelessWindowHint)
        self.anchor = anchor
        self.setObjectName("SemaAgentReasoningPopover")
        self.setAttribute(QtCore.Qt.WA_TranslucentBackground)
        self.setAccessibleName("推理强度选择")
        self.setFixedSize(236, 110)
        self.setStyleSheet(
            """
            #SemaAgentReasoningPopover {
              background: transparent;
              border: 0;
            }
            #SemaReasoningPopoverCard {
              background: palette(base);
              border: 1px solid palette(midlight);
              border-radius: 16px;
            }
            #SemaAgentReasoningPopover QLabel {
              color: palette(text);
            }
            #SemaReasoningPopoverTitle {
              font-size: 16px;
              font-weight: 600;
              color: palette(window-text);
            }
            #SemaReasoningSlider::groove:horizontal {
              height: 22px;
              border: 0;
              border-radius: 11px;
              background: palette(midlight);
            }
            #SemaReasoningSlider::sub-page:horizontal {
              border-radius: 11px;
              background: #3a9cff;
            }
            #SemaReasoningSlider::add-page:horizontal {
              border-radius: 11px;
              background: palette(midlight);
            }
            #SemaReasoningSlider::handle:horizontal {
              width: 28px;
              margin: -3px 0;
              border: 1px solid palette(midlight);
              border-radius: 14px;
              background: palette(base);
            }
            """
        )
        shell = QtWidgets.QVBoxLayout(self)
        shell.setContentsMargins(8, 8, 8, 12)
        self.card = QtWidgets.QFrame()
        self.card.setObjectName("SemaReasoningPopoverCard")
        self.card.setAttribute(QtCore.Qt.WA_StyledBackground)
        card_shadow = QtWidgets.QGraphicsDropShadowEffect(self.card)
        card_shadow.setBlurRadius(18)
        card_shadow.setOffset(0, 3)
        card_shadow.setColor(QtGui.QColor(0, 0, 0, 28))
        self.card.setGraphicsEffect(card_shadow)
        shell.addWidget(self.card)
        layout = QtWidgets.QVBoxLayout(self.card)
        layout.setContentsMargins(16, 11, 16, 9)
        layout.setSpacing(6)
        header = QtWidgets.QHBoxLayout()
        self.title = QtWidgets.QLabel()
        self.title.setObjectName("SemaReasoningPopoverTitle")
        self._apply_title_palette()
        header.addWidget(self.title)
        header.addStretch(1)
        layout.addLayout(header)
        self.slider = _ReasoningSlider()
        self.slider.setObjectName("SemaReasoningSlider")
        self.slider.setAccessibleName("推理强度")
        self.slider.setRange(0, len(self._EFFORTS) - 1)
        self.slider.setSingleStep(1)
        self.slider.setPageStep(1)
        self.slider.setTracking(True)
        self.slider.valueChanged.connect(self._slider_changed)
        layout.addWidget(self.slider)
        self._show_animation = None
        self.setCurrentData("high")

    def currentData(self) -> str:
        return self._EFFORTS[self.slider.value()][1]

    def currentText(self) -> str:
        return self._EFFORTS[self.slider.value()][0]

    def setCurrentData(self, effort: str) -> None:
        for index, (label, value) in enumerate(self._EFFORTS):
            if value != effort:
                continue
            blocked = self.slider.blockSignals(True)
            self.slider.setValue(index)
            self.slider.blockSignals(blocked)
            self.title.setText(
                {"low": "低级  ›", "high": "高级  ›", "max": "最大  ›"}[effort]
            )
            return
        raise ValueError("reasoning effort must be low, high, or max")

    def show_for_anchor(self) -> None:
        self._stop_show_animation()
        self._apply_title_palette()
        # At the default 430 px dock the card tracks the trigger pill. At the
        # 360 px minimum it keeps enough width for a calm, horizontal layout.
        self.setFixedWidth(max(236, self.anchor.width() + 16))
        screen = QtGui.QGuiApplication.screenAt(
            self.anchor.mapToGlobal(self.anchor.rect().center())
        ) or QtGui.QGuiApplication.primaryScreen()
        available = screen.availableGeometry()
        anchor_top = self.anchor.mapToGlobal(QtCore.QPoint(0, 0))
        anchor_bottom = self.anchor.mapToGlobal(
            QtCore.QPoint(0, self.anchor.height())
        )
        anchor_center = self.anchor.mapToGlobal(self.anchor.rect().center())
        x = anchor_center.x() - self.width() // 2
        x = max(available.left(), min(x, available.right() - self.width() + 1))
        # The popup frame reserves 12 px below the visible card for shadow.
        # Let that transparent area overlap the gap so the visible card sits
        # about 9 px above the trigger, matching the reference interaction.
        above = anchor_top.y() - self.height() + 3
        below = anchor_bottom.y() + 1
        y = above if above >= available.top() else below
        y = max(available.top(), min(y, available.bottom() - self.height() + 1))
        target = QtCore.QPoint(x, y)
        start_y = max(
            available.top(),
            min(target.y() + 7, available.bottom() - self.height() + 1),
        )
        start = QtCore.QPoint(target.x(), start_y)
        self.move(start)
        self.setWindowOpacity(0.0)
        self.show()
        self.raise_()
        opacity = QtCore.QPropertyAnimation(self, b"windowOpacity", self)
        opacity.setDuration(140)
        opacity.setStartValue(0.0)
        opacity.setEndValue(1.0)
        opacity.setEasingCurve(QtCore.QEasingCurve.OutCubic)
        position = QtCore.QPropertyAnimation(self, b"pos", self)
        position.setDuration(140)
        position.setStartValue(start)
        position.setEndValue(target)
        position.setEasingCurve(QtCore.QEasingCurve.OutCubic)
        group = QtCore.QParallelAnimationGroup(self)
        group.addAnimation(opacity)
        group.addAnimation(position)
        group.finished.connect(lambda: self._show_animation_finished(group))
        self._show_animation = group
        group.start()

    def hideEvent(self, event) -> None:
        self._stop_show_animation()
        super().hideEvent(event)

    def _stop_show_animation(self) -> None:
        group = self._show_animation
        if group is None:
            return
        self._show_animation = None
        group.stop()
        group.deleteLater()

    def _apply_title_palette(self) -> None:
        app_palette = QtWidgets.QApplication.palette()
        background = app_palette.color(QtGui.QPalette.Base)
        foreground = app_palette.color(QtGui.QPalette.Text)
        foreground_weight = 0.62
        muted = QtGui.QColor(
            round(foreground.red() * foreground_weight + background.red() * (1.0 - foreground_weight)),
            round(foreground.green() * foreground_weight + background.green() * (1.0 - foreground_weight)),
            round(foreground.blue() * foreground_weight + background.blue() * (1.0 - foreground_weight)),
        )
        palette = self.title.palette()
        palette.setColor(QtGui.QPalette.WindowText, muted)
        self.title.setPalette(palette)

    def _show_animation_finished(self, group) -> None:
        if self._show_animation is not group:
            return
        self._show_animation = None
        if self.isVisible():
            self.slider.setFocus()
        group.deleteLater()

    def _slider_changed(self, index: int) -> None:
        _, effort = self._EFFORTS[index]
        self.title.setText(
            {"low": "低级  ›", "high": "高级  ›", "max": "最大  ›"}[effort]
        )
        self.effortChanged.emit(effort)


class _ReasoningEffortButton(QtWidgets.QToolButton):
    _EFFORTS = _ReasoningPopover._EFFORTS

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("SemaAgentReasoning")
        self.setAccessibleName("推理强度")
        self.setCursor(QtCore.Qt.PointingHandCursor)
        self.setToolTipDuration(4000)
        self.setSizePolicy(
            QtWidgets.QSizePolicy.Expanding,
            QtWidgets.QSizePolicy.Fixed,
        )
        self.setMinimumWidth(156)
        self._effort_popover = _ReasoningPopover(self)
        self._effort_popover.effortChanged.connect(self.setCurrentData)
        self.clicked.connect(self.show_effort_popover)
        self.setCurrentData("high")

    def currentData(self) -> str:
        return self._current_effort

    def currentText(self) -> str:
        return self._current_label

    def effortPopover(self) -> _ReasoningPopover:
        return self._effort_popover

    def setCurrentData(self, effort: str) -> None:
        labels = {value: label for label, value in self._EFFORTS}
        if effort not in labels:
            raise ValueError("reasoning effort must be low, high, or max")
        self._current_effort = effort
        self._current_label = labels[effort]
        self._effort_popover.setCurrentData(effort)
        self.setText(f"思考强度  {self._current_label}  ⌄")
        self.setToolTip(f"选择 Agent 的推理强度（当前：{self._current_label}）")

    def show_effort_popover(self) -> None:
        if self._effort_popover.isVisible():
            self._effort_popover.hide()
            return
        self._effort_popover.show_for_anchor()


class AgentDock(QtWidgets.QDockWidget):
    def __init__(self, controller, parent=None) -> None:
        super().__init__("OpenVac", parent)
        self.controller = controller
        self.current_state = None
        self._agent_enabled = True
        self.setObjectName("SemaCADAgentDock")
        self.setAllowedAreas(QtCore.Qt.LeftDockWidgetArea | QtCore.Qt.RightDockWidgetArea)
        self.setMinimumWidth(360)
        self.resize(430, 720)

        content = QtWidgets.QWidget()
        content.setObjectName("SemaAgentContent")
        root = QtWidgets.QVBoxLayout(content)
        root.setContentsMargins(14, 12, 14, 16)
        root.setSpacing(10)

        header = QtWidgets.QHBoxLayout()
        title = QtWidgets.QLabel("OpenVac")
        title.setObjectName("SemaAgentTitle")
        self.document_label = QtWidgets.QLabel("未打开文档")
        self.document_label.setObjectName("SemaDocumentStatus")
        self.document_label.setAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
        header.addWidget(title)
        header.addStretch(1)
        header.addWidget(self.document_label)
        root.addLayout(header)

        self.scroll = QtWidgets.QScrollArea()
        self.scroll.setObjectName("SemaAgentTimeline")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QtWidgets.QFrame.NoFrame)
        self.timeline = QtWidgets.QWidget()
        self.timeline.setObjectName("SemaAgentTimelineContent")
        self.timeline_layout = QtWidgets.QVBoxLayout(self.timeline)
        self.timeline_layout.setContentsMargins(2, 4, 2, 8)
        self.timeline_layout.setSpacing(9)
        self.timeline_layout.addStretch(1)
        self.scroll.setWidget(self.timeline)
        root.addWidget(self.scroll, 1)

        self.plan_card = QtWidgets.QFrame()
        self.plan_card.setObjectName("SemaAgentPlanCard")
        card = QtWidgets.QVBoxLayout(self.plan_card)
        card.setContentsMargins(13, 12, 13, 12)
        card.setSpacing(8)
        self.card_stage = QtWidgets.QLabel("候选计划")
        self.card_stage.setObjectName("SemaAgentCardStage")
        self.card_summary = QtWidgets.QLabel()
        self.card_summary.setObjectName("SemaAgentCardSummary")
        self.card_summary.setWordWrap(True)
        self.card_details = QtWidgets.QLabel()
        self.card_details.setObjectName("SemaAgentCardDetails")
        self.card_details.setWordWrap(True)
        self.card_status = QtWidgets.QLabel()
        self.card_status.setObjectName("SemaAgentCardStatus")
        self.card_status.setWordWrap(True)
        card.addWidget(self.card_stage)
        card.addWidget(self.card_summary)
        card.addWidget(self.card_details)
        card.addWidget(self.card_status)

        card_actions = QtWidgets.QHBoxLayout()
        self.card_primary = QtWidgets.QPushButton("执行此计划")
        self.card_primary.setObjectName("SemaAgentPrimaryAction")
        self.card_primary.setEnabled(False)
        self.card_primary.clicked.connect(self._primary_action)
        self.revise_button = QtWidgets.QPushButton("再次修改")
        self.revise_button.clicked.connect(self._open_feedback)
        self.cancel_button = QtWidgets.QPushButton("取消")
        self.cancel_button.clicked.connect(self._cancel)
        card_actions.addWidget(self.card_primary)
        card_actions.addWidget(self.revise_button)
        card_actions.addStretch(1)
        card_actions.addWidget(self.cancel_button)
        card.addLayout(card_actions)

        self.feedback = QtWidgets.QPlainTextEdit()
        self.feedback.setPlaceholderText("说明要修改的内容")
        self.feedback.setMaximumHeight(72)
        self.feedback.setVisible(False)
        self.feedback_submit = QtWidgets.QPushButton("提交修改")
        self.feedback_submit.clicked.connect(self._submit_feedback)
        self.feedback_submit.setVisible(False)
        card.addWidget(self.feedback)
        card.addWidget(self.feedback_submit)
        self.plan_card.setVisible(False)
        self.timeline_layout.insertWidget(self.timeline_layout.count() - 1, self.plan_card)

        self.composer = QtWidgets.QFrame()
        self.composer.setObjectName("SemaAgentComposer")
        composer_shadow = QtWidgets.QGraphicsDropShadowEffect(self.composer)
        composer_shadow.setBlurRadius(16)
        composer_shadow.setOffset(0, 3)
        composer_shadow.setColor(QtGui.QColor(0, 0, 0, 24))
        self.composer.setGraphicsEffect(composer_shadow)
        composer_layout = QtWidgets.QVBoxLayout(self.composer)
        composer_layout.setContentsMargins(15, 8, 11, 6)
        composer_layout.setSpacing(4)
        self.prompt = QtWidgets.QPlainTextEdit()
        self.prompt.setObjectName("SemaAgentPrompt")
        self.prompt.setPlaceholderText("随心输入")
        self.prompt.setFixedHeight(52)
        composer_layout.addWidget(self.prompt)
        controls = QtWidgets.QHBoxLayout()
        controls.setSpacing(4)
        self.plan_mode_button = QtWidgets.QToolButton()
        self.plan_mode_button.setObjectName("SemaAgentPlanMode")
        self.plan_mode_button.setText("计划模式")
        self.plan_mode_button.setAccessibleName("计划模式")
        self.plan_mode_button.setToolTip("开启后先展示计划，确认后再进行本地试算")
        self.plan_mode_button.setToolTipDuration(4000)
        self.plan_mode_button.setCursor(QtCore.Qt.PointingHandCursor)
        self.plan_mode_button.setFixedWidth(72)
        self.plan_mode_button.setCheckable(True)
        self.plan_mode_button.setChecked(False)
        self.plan_mode_button.toggled.connect(self._plan_mode_toggled)
        self._plan_mode_toggled(False)
        self.reasoning = _ReasoningEffortButton()
        self.settings_button = QtWidgets.QToolButton()
        self.settings_button.setObjectName("SemaAgentSettings")
        self.settings_button.setText("⚙︎")
        self.settings_button.setAccessibleName("设置")
        self.settings_button.setToolTip("打开 Agent 设置")
        self.settings_button.setToolTipDuration(4000)
        self.settings_button.setCursor(QtCore.Qt.PointingHandCursor)
        self.settings_button.setFixedSize(28, 28)
        self.settings_button.clicked.connect(controller.show_provider_settings)
        self.send_button = QtWidgets.QToolButton()
        self.send_button.setObjectName("SemaAgentSend")
        self.send_button.setText("↑")
        self.send_button.setAccessibleName("发送")
        self.send_button.setToolTip("发送消息")
        self.send_button.setToolTipDuration(4000)
        self.send_button.setCursor(QtCore.Qt.PointingHandCursor)
        self.send_button.setFixedSize(30, 30)
        self.send_button.clicked.connect(self._submit)
        controls.addWidget(self.plan_mode_button)
        controls.addWidget(self.reasoning, 1)
        controls.addWidget(self.settings_button)
        controls.addWidget(self.send_button)
        composer_layout.addLayout(controls)
        root.addWidget(self.composer)
        self.setWidget(content)

        # Compatibility adapters for older acceptance probes; there are no tabs.
        self.diagnostics_view = _TimelineAdapter(self)
        self.confirm_button = self.card_primary

    def refresh_document_state(self) -> None:
        doc = App.ActiveDocument
        if doc is None:
            self.document_label.setText("未打开文档")
        else:
            gui_document = Gui.getDocument(doc.Name)
            dirty = "未保存" if bool(getattr(gui_document, "Modified", False)) else "已打开"
            self.document_label.setText(f"{doc.Label} · {dirty}")
        self.send_button.setEnabled(self._agent_enabled)

    def restore_conversation(self, messages) -> None:
        for message in messages:
            if message.role == "user":
                self.append_timeline("你", message.content, kind="user")
            elif message.role == "assistant":
                self.append_timeline("", message.content, kind="assistant")

    def reset_timeline(self) -> None:
        for index in range(self.timeline_layout.count() - 1, -1, -1):
            item = self.timeline_layout.itemAt(index)
            widget = item.widget()
            if widget is None or widget is self.plan_card:
                continue
            self.timeline_layout.removeWidget(widget)
            widget.deleteLater()
        self.clear_document_card()

    def clear_document_card(self) -> None:
        self.current_state = None
        self.plan_card.setVisible(False)
        self.feedback.setVisible(False)
        self.feedback_submit.setVisible(False)

    def show_restored_result(self, state, message: str) -> None:
        self.current_state = state
        self.plan_card.setVisible(True)
        self.card_stage.setText("已执行")
        self.card_summary.setText(state.preview_summary or "建模运行已完成")
        self.card_details.setText("")
        self.card_status.setText(message)
        self.card_primary.setEnabled(False)
        self.revise_button.setEnabled(False)
        self.cancel_button.setEnabled(False)

    def disable_agent(self, reason: str) -> None:
        self._agent_enabled = False
        self.send_button.setEnabled(False)
        self.prompt.setEnabled(False)
        self.append_timeline("Agent 已停用", reason, kind="error")

    def _submit(self) -> None:
        text = self.prompt.toPlainText().strip()
        if not text:
            return
        self.append_timeline("你", text, kind="user")
        self.prompt.clear()
        self.controller.submit(
            text,
            "plan" if self.plan_mode_button.isChecked() else "normal",
            str(self.reasoning.currentData()),
            self,
        )

    def _plan_mode_toggled(self, enabled: bool) -> None:
        self.plan_mode_button.setToolTip(
            "关闭计划模式：返回常态模式"
            if enabled
            else "开启计划模式：先查看计划，再开始本地试算"
        )

    def _primary_action(self) -> None:
        if self.current_state is None:
            return
        phase = str(self.current_state.phase.value)
        if phase == "PLAN_READY":
            self.controller.execute_plan(
                self.current_state.task_id,
                self.current_state.candidate_revision,
                self.current_state.generation,
                self,
            )
        elif phase == "PREVIEW_READY":
            self.controller.approve_preview(
                self.current_state.task_id,
                self.current_state.generation,
                self.current_state.preview_hash,
                self,
            )

    def _open_feedback(self) -> None:
        self.feedback.setVisible(True)
        self.feedback_submit.setVisible(True)
        self.feedback.setFocus()

    def _submit_feedback(self) -> None:
        if self.current_state is None:
            return
        feedback = self.feedback.toPlainText().strip()
        if not feedback:
            return
        self.controller.revise_plan(self.current_state.task_id, feedback, self)
        self.feedback.clear()
        self.feedback.setVisible(False)
        self.feedback_submit.setVisible(False)

    def _cancel(self) -> None:
        if self.current_state is not None:
            self.controller.cancel_run(self.current_state.task_id, self)

    def set_busy(self, busy: bool, label: str = "正在生成计划…") -> None:
        self.send_button.setEnabled(not busy and self._agent_enabled)
        self.send_button.setText("…" if busy else "↑")
        self.send_button.setToolTip("正在处理，请稍候" if busy else "发送消息")
        if busy and self.plan_card.isVisible():
            self.card_status.setText(label)

    def append_timeline(self, title: str, message: str, *, kind: str = "event") -> None:
        item = QtWidgets.QFrame()
        item.setProperty("timelineKind", kind)
        item_layout = QtWidgets.QVBoxLayout(item)
        item_layout.setContentsMargins(10, 8, 10, 8)
        item_layout.setSpacing(3)
        heading = QtWidgets.QLabel(title)
        heading.setObjectName("SemaAgentTimelineTitle")
        body = QtWidgets.QLabel(message)
        body.setObjectName("SemaAgentTimelineBody")
        body.setWordWrap(True)
        body.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
        if title:
            item_layout.addWidget(heading)
        else:
            heading.deleteLater()
        item_layout.addWidget(body)
        self.timeline_layout.insertWidget(self.timeline_layout.count() - 1, item)
        QtCore.QTimer.singleShot(
            0,
            lambda: self.scroll.verticalScrollBar().setValue(
                self.scroll.verticalScrollBar().maximum()
            ),
        )

    def show_event(self, event) -> None:
        elapsed = f" · {event.elapsed_ms / 1000:.1f}s" if event.elapsed_ms is not None else ""
        self.append_timeline("Thinking" + elapsed, event.message, kind="thinking")

    def show_error(self, message: str) -> None:
        self.append_timeline("Sema Agent", message, kind="error")

    def show_assistant_reply(self, message: str, *, elapsed_ms: int | None = None) -> None:
        if elapsed_ms is not None:
            self.append_timeline(
                f"Thinking · {elapsed_ms / 1000:.1f}s",
                "已完成对话路由",
                kind="thinking",
            )
        self.append_timeline("", message, kind="assistant")

    def show_candidate_plan(self, plan, model: str, state=None) -> None:
        self.current_state = state or self.current_state
        self.plan_card.setVisible(True)
        self.card_stage.setText("候选计划")
        self.card_summary.setText(plan.summary or "计划需要补充信息")
        if plan.clarification_questions:
            self.card_details.setText("\n".join(f"• {item}" for item in plan.clarification_questions))
            self.card_status.setText("请在卡片内补充信息后提交修改。")
            self.card_primary.setEnabled(False)
            self.feedback.setVisible(True)
            self.feedback_submit.setVisible(True)
        else:
            self.card_details.setText(
                "\n".join(f"{index + 1}. {operation.kind}" for index, operation in enumerate(plan.proposed_operations))
            )
            self.card_status.setText(f"由 {model} 生成；尚未写入文档。")
            self.card_primary.setText("执行此计划")
            self.card_primary.setEnabled(True)
        self.revise_button.setEnabled(True)
        self.cancel_button.setEnabled(True)

    def show_compiling(self, state) -> None:
        self.current_state = state
        self.plan_card.setVisible(True)
        self.card_stage.setText("本地试算")
        self.card_status.setText("正在本地试算…")
        self.card_primary.setText("正在本地试算…")
        self.card_primary.setEnabled(False)
        self.revise_button.setEnabled(False)

    def show_preview(self, preview, state=None) -> None:
        self.current_state = state or self.current_state
        self.plan_card.setVisible(True)
        lines: list[str] = []
        for item in preview.feature_diff:
            lines.append(f"• {item.get('change')}: {item.get('name')} ({item.get('typeId')})")
        for item in preview.parameter_diff:
            lines.append(
                f"• {item.get('object')}.{item.get('property')}: "
                f"{item.get('before')} → {item.get('after')}"
            )
        self.card_stage.setText("本地预览")
        self.card_details.setText("\n".join(lines) or "本地几何与不变量检查已通过。")
        self.card_status.setText("确认前当前文档没有变化；批准只对本次预览有效。")
        self.card_primary.setText("同意执行")
        self.card_primary.setEnabled(True)
        self.revise_button.setEnabled(True)

    def invalidate_preview(self, state, reason: str) -> None:
        self.current_state = state
        self.plan_card.setVisible(True)
        self.card_stage.setText("预览已失效")
        self.card_status.setText(reason)
        self.card_primary.setEnabled(False)
        self.revise_button.setEnabled(False)

    def show_cancelled(self, state) -> None:
        self.current_state = state
        self.card_stage.setText("任务已取消")
        self.card_status.setText("不会写入当前文档。")
        self.card_primary.setEnabled(False)
        self.revise_button.setEnabled(False)
        self.cancel_button.setEnabled(False)

    def show_commit_result(self, message: str, success: bool, state=None) -> None:
        self.current_state = state or self.current_state
        self.append_timeline("Sema Agent", message, kind="success" if success else "error")
        self.card_stage.setText("已执行" if success else "执行被阻止")
        self.card_status.setText(message)
        self.card_primary.setEnabled(False)
        self.revise_button.setEnabled(False)
        self.cancel_button.setEnabled(False)
        self.refresh_document_state()


class ProviderSettingsDialog(QtWidgets.QDialog):
    def __init__(self, controller, parent=None) -> None:
        super().__init__(parent)
        self.controller = controller
        self.setWindowTitle("semaCAD 设置")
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
        update_group = QtWidgets.QGroupBox("软件更新")
        update_layout = QtWidgets.QVBoxLayout(update_group)
        self.automatic_updates = QtWidgets.QCheckBox("每天自动检查 Beta 更新")
        update_available = bool(
            getattr(getattr(controller, "updates", None), "available", False)
        )
        if update_available:
            self.automatic_updates.setChecked(controller.automatic_update_checks())
            self.automatic_updates.toggled.connect(self._update_schedule_changed)
        else:
            self.automatic_updates.setEnabled(False)
        update_layout.addWidget(self.automatic_updates)
        update_note = QtWidgets.QLabel(
            "仅检查；下载、安装和重启始终由你确认。不会上传系统画像。"
        )
        update_note.setObjectName("SemaPrivacyLabel")
        update_note.setWordWrap(True)
        update_layout.addWidget(update_note)
        check_now = QtWidgets.QPushButton("立即检查")
        check_now.setEnabled(update_available)
        check_now.clicked.connect(controller.check_for_updates)
        update_layout.addWidget(check_now)
        layout.addWidget(update_group)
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

    def _update_schedule_changed(self, enabled: bool) -> None:
        try:
            self.controller.set_automatic_update_checks(enabled)
        except Exception as error:
            self.automatic_updates.blockSignals(True)
            self.automatic_updates.setChecked(not enabled)
            self.automatic_updates.blockSignals(False)
            self.note.setText("更新设置失败：" + str(error))

    def _saved(self, result: dict) -> None:
        self.key.clear()
        self.key.setEnabled(True)
        self.note.setText("DeepSeek API Key 已写入 macOS 钥匙串。")

    def _failed(self, message: str) -> None:
        self.key.setEnabled(True)
        self.note.setText("写入失败：" + message)
