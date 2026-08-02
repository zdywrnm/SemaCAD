from __future__ import annotations

import FreeCADGui as Gui

from .controller import controller


class _Command:
    menu_text = ""
    tool_tip = ""
    icon = "icons/semacad.svg"

    def GetResources(self):
        return {
            "MenuText": self.menu_text,
            "ToolTip": self.tool_tip,
            "Pixmap": controller.resource_path(self.icon),
        }

    def IsActive(self):
        return True


class HomeCommand(_Command):
    menu_text = "semaCAD 首页"
    tool_tip = "打开新建、最近文档、API 设置与恢复入口"

    def Activated(self):
        controller.show_home()


class NewCommand(_Command):
    menu_text = "新建参数化零件"
    tool_tip = "在当前 semaCAD 应用中创建新的 FreeCAD 文档"

    def Activated(self):
        controller.new_document()


class OpenCommand(_Command):
    menu_text = "打开 FCStd"
    tool_tip = "打开 FreeCAD FCStd 文档"

    def Activated(self):
        controller.open_document()


class AgentDockCommand(_Command):
    menu_text = "智能建模面板"
    tool_tip = "显示 Agent 观察、计划、预览与确认面板"

    def Activated(self):
        controller.show_agent_dock()


class AdvancedCADCommand(_Command):
    menu_text = "高级 CAD"
    tool_tip = "在同一应用、同一文档中进入完整 Part Design 工作区"

    def Activated(self):
        controller.activate_advanced_cad()


class ProviderSettingsCommand(_Command):
    menu_text = "模型 API 设置"
    tool_tip = "配置存储于 macOS 钥匙串的 DeepSeek API Key"

    def Activated(self):
        controller.show_provider_settings()


class AboutCommand(_Command):
    menu_text = "关于 semaCAD"
    tool_tip = "查看版本、FreeCAD 归属和本地隐私说明"

    def Activated(self):
        controller.about()


def register_commands() -> None:
    commands = {
        "SemaCAD_Home": HomeCommand(),
        "SemaCAD_New": NewCommand(),
        "SemaCAD_Open": OpenCommand(),
        "SemaCAD_AgentDock": AgentDockCommand(),
        "SemaCAD_AdvancedCAD": AdvancedCADCommand(),
        "SemaCAD_ProviderSettings": ProviderSettingsCommand(),
        "SemaCAD_About": AboutCommand(),
    }
    for name, command in commands.items():
        Gui.addCommand(name, command)
