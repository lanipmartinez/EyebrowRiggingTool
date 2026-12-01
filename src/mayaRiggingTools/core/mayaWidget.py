import maya.cmds as mc
from PySide6.QtWidgets import QMainWindow, QWidget
from PySide6.QtCore import Qt

import maya.OpenMayaUI as omui
from shiboken6 import wrapInstance

#   GetMayaMainWindow (will return) QMainWindow
def GetMayaMainWindow()->QMainWindow:
    mayaMainWindow = omui.MQtUtil.mainWindow()
    #mayaMainWindow is a low C++ object, we convert it to an integer to get it's address, and then we convet to python QMainWindow
    return wrapInstance(int(mayaMainWindow), QMainWindow)

def RemoveWidgetWithHash(hashName):
    for widget in GetMayaMainWindow().findChildren(QWidget, hashName):

        # close the Window
        widget.deleteLater()

# creates a class caled QMayaWidget that is based on QWidget...
class QMayaWidget(QWidget):
    def __init__(self):
        super().__init__(parent = GetMayaMainWindow())

        # remove any existing widget that has the hash name...
        RemoveWidgetWithHash(self.GetWidgetHash())

        # give every new instance of this widget the same widget hash as their name...
        self.setObjectName(self.GetWidgetHash())
        self.setWindowFlags(Qt.WindowType.Window)

    # a hash is a globally unique id 
    def GetWidgetHash(self):
        return "13945c0ad45ffad38f03dcf453803a923d0ede062f06d7494ad29d4968664c68"
    