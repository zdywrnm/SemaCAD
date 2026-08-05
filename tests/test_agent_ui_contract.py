from __future__ import annotations

from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]


class AgentUIContractTests(unittest.TestCase):
    def test_v4_dock_is_one_timeline_without_tabs(self) -> None:
        source = (
            ROOT / "src/workbench/Mod/SemaCAD/semacad_ui/ui.py"
        ).read_text(encoding="utf-8")
        agent_source = source[source.index("class AgentDock"):source.index("class ProviderSettingsDialog")]
        self.assertIn('super().__init__("OpenVac"', agent_source)
        self.assertIn('QtWidgets.QLabel("OpenVac")', agent_source)
        self.assertNotIn('QtWidgets.QLabel("Sema Agent")', agent_source)
        self.assertIn('self.setObjectName("SemaCADAgentDock")', agent_source)
        self.assertIn("self.setMinimumWidth(360)", agent_source)
        self.assertIn("self.resize(430, 720)", agent_source)
        self.assertNotIn("QTabWidget", agent_source)
        self.assertIn('self.plan_mode_button.setText("计划模式")', agent_source)
        self.assertIn("self.plan_mode_button.setCheckable(True)", agent_source)
        self.assertIn("self.plan_mode_button.setChecked(False)", agent_source)
        self.assertIn('"plan" if self.plan_mode_button.isChecked() else "normal"', agent_source)
        self.assertNotIn("self.mode = QtWidgets.QComboBox()", agent_source)
        self.assertIn("class _ReasoningEffortButton", source)
        self.assertIn("class _ReasoningPopover", source)
        self.assertIn('self.reasoning = _ReasoningEffortButton()', agent_source)
        self.assertIn('self.setText(f"思考强度  {self._current_label}  ⌄")', source)
        self.assertIn('(("低", "low"), ("高", "high"), ("最大", "max"))', source)
        self.assertIn('self.setCurrentData("high")', source)
        self.assertIn('self.slider.setRange(0, len(self._EFFORTS) - 1)', source)
        self.assertIn("class _ReasoningSlider", source)
        self.assertNotIn("SemaReasoningLevelLabel", source)
        self.assertIn('QtCore.QEasingCurve.OutCubic', source)
        self.assertIn('opacity.setDuration(140)', source)
        self.assertNotIn('QLabel("ϟ")', source)

    def test_composer_matches_approved_floating_input_design(self) -> None:
        source = (
            ROOT / "src/workbench/Mod/SemaCAD/semacad_ui/ui.py"
        ).read_text(encoding="utf-8")
        self.assertIn('self.prompt.setPlaceholderText("随心输入")', source)
        self.assertIn("self.prompt.setFixedHeight(52)", source)
        self.assertIn('self.settings_button.setText("⚙︎")', source)
        self.assertIn('self.send_button.setText("↑")', source)
        self.assertIn("QGraphicsDropShadowEffect", source)

        qss = (
            ROOT / "src/workbench/Mod/SemaCAD/Resources/styles/semacad-light.qss"
        ).read_text(encoding="utf-8")
        self.assertIn("#SemaCADAgentDock #SemaAgentComposer", qss)
        self.assertIn("border-radius: 22px;", qss)
        self.assertIn("#SemaCADAgentDock #SemaAgentPlanMode:checked", qss)
        self.assertIn("#SemaCADAgentDock #SemaAgentSettings", qss)
        self.assertIn("#SemaCADAgentDock #SemaAgentSend", qss)
        self.assertIn("#SemaCADAgentDock #SemaAgentReasoning:hover", qss)
        self.assertIn("#SemaCADAgentDock #SemaAgentSend:pressed", qss)

    def test_composer_controls_have_chinese_hover_help(self) -> None:
        source = (
            ROOT / "src/workbench/Mod/SemaCAD/semacad_ui/ui.py"
        ).read_text(encoding="utf-8")
        for text in (
            "开启计划模式：先查看计划，再开始本地试算",
            "选择 Agent 的推理强度",
            "打开 Agent 设置",
            "发送消息",
        ):
            self.assertIn(text, source)

    def test_same_card_drives_plan_shadow_and_approval(self) -> None:
        source = (
            ROOT / "src/workbench/Mod/SemaCAD/semacad_ui/ui.py"
        ).read_text(encoding="utf-8")
        self.assertIn('self.card_primary.setText("执行此计划")', source)
        self.assertIn('self.card_primary.setText("正在本地试算…")', source)
        self.assertIn('self.card_primary.setText("同意执行")', source)
        self.assertIn('self.revise_button = QtWidgets.QPushButton("再次修改")', source)

    def test_agent_styles_are_scoped_and_small_text_uses_palette_window_text(self) -> None:
        qss = (
            ROOT / "src/workbench/Mod/SemaCAD/Resources/styles/semacad-light.qss"
        ).read_text(encoding="utf-8")
        agent_rules = qss[qss.index("#SemaCADAgentDock") :]
        for block in agent_rules.split("}"):
            if "{" not in block:
                continue
            selectors = block.split("{", 1)[0]
            for selector in selectors.split(","):
                self.assertTrue(selector.strip().startswith("#SemaCADAgentDock"), selector)
        self.assertIn("color: palette(window-text);", agent_rules)

    def test_global_menu_pins_macos_action_roles(self) -> None:
        source = (
            ROOT / "src/workbench/Mod/SemaCAD/semacad_ui/controller.py"
        ).read_text(encoding="utf-8")
        menu_source = source[
            source.index("def _install_global_menu") : source.index(
                "def set_agent_dock_visible"
            )
        ]
        self.assertIn('menu.menuAction().setData("semaCAD")', menu_source)
        self.assertIn("menu.menuAction().setMenuRole", menu_source)
        self.assertIn("QtGui.QAction.MenuRole.NoRole", menu_source)
        self.assertIn("settings.setMenuRole(QtGui.QAction.MenuRole.PreferencesRole)", menu_source)
        self.assertIn("check_updates.setMenuRole(QtGui.QAction.MenuRole.NoRole)", menu_source)
        self.assertIn("recovery.setMenuRole(QtGui.QAction.MenuRole.NoRole)", menu_source)
        self.assertIn("about.setMenuRole(QtGui.QAction.MenuRole.AboutRole)", menu_source)


if __name__ == "__main__":
    unittest.main()
