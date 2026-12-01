import importlib #imports our python library module
import mayaRiggingTools.core.mayaUtilities
importlib.reload(mayaRiggingTools.core.mayaUtilities)
from maya.OpenMaya import MVector


#import our mayawidget module from our mayaRigginTools
import mayaRiggingTools.core.mayaWidget
#import our mayaUtilities module
import mayaRiggingTools.core.mayaUtilities

#reloads our mayawidget module
importlib.reload(mayaRiggingTools.core.mayaWidget)
#reloads our mayariggingtools
importlib.reload(mayaRiggingTools.core.mayaUtilities)

#imports the getParent helper
from mayaRiggingTools.core.mayaWidget import QMayaWidget

#imports the qMayaWidget class for the tool window
from mayaRiggingTools.core.mayaUtilities import (GetParent, 
                                                 CreateFKCircleControllerForJnt, 
                                                 CreateIKBoxControllerForJnt, 
                                                 CreatePlus,
                                                 GetPosAsMVec,
                                                 PrintVec,
                                                 SetPosToMVec,
                                                 SetCurveLineWidth,
                                                 SetControllerColor
                                                 )
from PySide6.QtGui import QRegularExpressionValidator, QColor


#import the classes that can be added into your window
from PySide6.QtWidgets import QVBoxLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QMessageBox, QDoubleSpinBox, QColorDialog
#import mayas commands as mc
import maya.cmds as mc

#if there aren't any issues, pass over this class :)
class LimbRiggerException(Exception):
    pass

######### LIMB RIGGER WIDGET #############################################################

#our class of LimbRigger is to contain all of our defs (what we select, if we rig something...)
class EyebrowRigger:
    def __init__(self):
        self.nameBase = None
        self.verticeChosen = None

    def SelectOnlyVertices(self):

        sel = cmds.ls(selectiion = True, flatten = True)
        verts = cmds.filterExpand(sel, selectionMask=)
        




#############################################################################################
class LimbRigger:
    #we are defining (and initiating) these parts of the LimbRigger class
    # base name, root joint, mid joint, end joint
    def __init__(self):
        self.nameBase = None
        self.rootJnt = None
        self.midJnt = None
        self.endJnt = None
        #size (radius) of the fk circles and ik box controllers
        self.controllerSize = 10
        #line thickness of the controller curves (1 is Maya's normal thickness)
        self.controllerThickness = 1
        #controller color as (r, g, b) from 0 to 1, default is yellow
        self.controllerColor = (1.0, 1.0, 0.0)

    #define the collection of selected joints
    def CollectSelectionAsJnts(self):
        selection = mc.ls(sl=True)
        #if this selection does not equal 3 selected joints
        if not selection or len(selection)!= 3:
            #bring up a warning to let user know to select correct joints
            raise LimbRiggerException(f"{selection} is the wrong selection, please select the root, middle, and end joints")

        #for the selected items within our selection...
        for selected in selection:
            #if our object type that is selected is not a joint/joints
            if mc.objectType(selected) != "joint":
                #raise a warning to let the user know that we do not have a joint and/or the root, middle or end joints
                raise LimbRiggerException(f"{selected} is not a joint, please select th root, middle, and end joints.")

        #if our selection is not parented or is not a part of a limb chain
        if GetParent(selection[2]) != selection[1] or GetParent(selection[1]) != selection[0]:
            #raise a warning to let the user know that our joints are not a part of a limb chain/are not parented.
            raise LimbRiggerException(f"selected joints are not a limb chain: {selection}")


        self.rootJnt = selection[0]
        self.midJnt = selection[1]
        self.endJnt = selection[2]




    #####################################
    #          RIG LIMB                 #
    ##################################### 
    #define the rigLimb 
    def RigLimb(self):
        endCtrl, endCtrlGrp = CreateFKCircleControllerForJnt(self.endJnt, self.controllerSize)
        midCtrl, midCtrlGrp = CreateFKCircleControllerForJnt(self.midJnt, self.controllerSize)
        rootCtrl, rootCtrlGrp = CreateFKCircleControllerForJnt(self.rootJnt, self.controllerSize)

        mc.parent(endCtrlGrp, midCtrlGrp)
        mc.parent(midCtrlGrp, rootCtrlGrp)


        ikEndCtrl, ikEndCtrlGrp = CreateIKBoxControllerForJnt(self.endJnt, self.controllerSize)

        ikHandleName = f"ikHandle_{self.nameBase}"
        mc.ikHandle(n=ikHandleName, sj=self.rootJnt, ee=self.endJnt, sol="ikRPsolver")

        rootJntPos = GetPosAsMVec(self.rootJnt)
        endJntPos = GetPosAsMVec(self.endJnt)
        poleVectorValues = mc.getAttr(f"{ikHandleName}.poleVector")[0]
        poleVector = MVector(poleVectorValues[0], poleVectorValues[1], poleVectorValues[2])
        poleVector.normalize()

        PrintVec(rootJntPos)
        PrintVec(endJntPos)
        PrintVec(poleVector)

        rootToEndVec:MVector = endJntPos - rootJntPos
        limbLength = rootToEndVec.length()

        poleVectorCtrlPos = rootJntPos + rootToEndVec/2.0 + poleVector * limbLength

        ikMidCtrl = f"ac_ik_{self.midJnt}"
        mc. spaceLocator(n=ikMidCtrl)

        ikMidCtrlGrp = f"{ikMidCtrl}_grp"
        mc.group(ikMidCtrl, n=ikMidCtrlGrp)

        SetPosToMVec(ikMidCtrlGrp, poleVectorCtrlPos)
        mc.poleVectorConstraint(ikMidCtrl, ikHandleName)

        mc.parent(ikHandleName, ikEndCtrl)

        ikfkBlendCtrl = CreatePlus(self.nameBase + "_ikfk_blend", 1)
        ikfkBlendCtrlGrp = f"{ikfkBlendCtrl}_grp"
        mc.group(ikfkBlendCtrl, n =ikfkBlendCtrlGrp)
        ikfkBlendPos = rootJntPos + MVector(rootJntPos.x, 0, 0)
        SetPosToMVec(ikfkBlendCtrl, ikfkBlendPos)

        ikfkBlendAttriName = "ikfk_blend"
        mc.addAttr(ikfkBlendCtrl, ln=ikfkBlendAttriName, k=True, min=0, max=1, at="double")
        ikfkBlendAttr = f"{ikfkBlendCtrl}.{ikfkBlendAttriName}"

        mc.setAttr(f"{ikfkBlendCtrl}.tx", lock=True, channelBox=False, k=False)
        mc.setAttr(f"{ikfkBlendCtrl}.ty", lock=True, channelBox=False, k=False)
        mc.setAttr(f"{ikfkBlendCtrl}.tz", lock=True, channelBox=False, k=False)

        mc.setAttr(f"{ikfkBlendCtrl}.sx", lock=True, channelBox=False, k=False)
        mc.setAttr(f"{ikfkBlendCtrl}.sy", lock=True, channelBox=False, k=False)
        mc.setAttr(f"{ikfkBlendCtrl}.sz", lock=True, channelBox=False, k=False)

        mc.setAttr(f"{ikfkBlendCtrl}.rx", lock=True, channelBox=False, k=False)
        mc.setAttr(f"{ikfkBlendCtrl}.ry", lock=True, channelBox=False, k=False)
        mc.setAttr(f"{ikfkBlendCtrl}.rz", lock=True, channelBox=False, k=False)

        mc.setAttr(f"{ikfkBlendCtrl}.v", lock=True, channelBox=False, k=False)

        endOrientConstraint = mc.orientConstraint(ikEndCtrl, self.endJnt)[0]

        mc.expression(s=f"{ikHandleName}.ikBlend={ikfkBlendAttr};")
        mc.expression(s=f"{ikEndCtrlGrp}.v={ikfkBlendAttr}")
        mc.expression(s=f"{ikMidCtrlGrp}.v={ikfkBlendAttr}")

        # finish rest of the rig:
        # 1. control the fk visibility with expression (only need 1 line to do this)
        mc.expression(s=f"{rootCtrlGrp}.v= 1-{ikfkBlendAttr}")

        #           2. control the ik/fk blend for the wrist rotation with expression too
        #           (should be 2 lines each controls one of the weight on the orient constraint)
        weights = mc.orientConstraint( endOrientConstraint, q=True, wal=True)
        mc.expression(s=f"{endOrientConstraint}.{weights[0]} = {ikfkBlendAttr}")
        mc.expression(s=f"{endOrientConstraint}.{weights[1]} = 1-{ikfkBlendAttr}")
    
        #                   3. group everything into a group with the name self.namebase+"_rig_grp"

        mc.group(rootCtrlGrp, ikfkBlendCtrlGrp, ikEndCtrlGrp, ikMidCtrlGrp,  n = self.nameBase + "_rig_grp")

        # apply the thickness and color to every controller of this rig
        # (the pole vector locator is not a curve, so it only gets the color)
        for ctrl in [rootCtrl, midCtrl, endCtrl, ikEndCtrl, ikfkBlendCtrl]:
            SetCurveLineWidth(ctrl, self.controllerThickness)
            SetControllerColor(ctrl, self.controllerColor)
        SetControllerColor(ikMidCtrl, self.controllerColor)

######### LIMB RIGGER WIDGET #############################################################

#our class for the limbrigger widget only
class LimbRiggerWidget(QMayaWidget):

    #define and initiate this widget
    def __init__(self):

        super().__init__()

        #this is our window title for our widget :)
        self.setWindowTitle("Limb Rigger")
        self.rigger = LimbRigger()

        masterLayout = QVBoxLayout()        #make the masterLayout a vertical layout
        self.setLayout(masterLayout)         #set out the masterLayout manages UI elements like buttons, text boxes etc.
        masterLayout.addWidget(QLabel("Please select the root, middle, and end joint of the limb:"))        #add to the widget a line of text that states the main purpose of our limb rigger widget


        #make the jointinfolayout a horizontal layout
        jntInfoLayout = QHBoxLayout()

        #add the joint infor layout to the master layout
        masterLayout.addLayout(jntInfoLayout)

        #this is when we want to add another layout to our existing jntinfolayout
        jntInfoLayout.addLayout(jntInfoLayout)

        #in jntInfoLayout, add to the widget a line of text that asks for joints
        jntInfoLayout.addWidget(QLabel("Joints:"))

        #jntselectionline will now have a text box to input text
        self.jntSelectionLineEdit = QLineEdit()

        #making this read only
        self.jntSelectionLineEdit.setReadOnly(True)

        #adding selection line widget to our jntinfo layout
        jntInfoLayout.addWidget(self.jntSelectionLineEdit)

        #this collectjntname button with do something when this button is clicked
        collectJntNameBtn = QPushButton("<<<")

        #the collectjntname method runs when our collectjntname button is clicked
        collectJntNameBtn.clicked.connect(self.CollectJntNameBtnClicked)

        #assign the joint name button widget to our joint info layout 
        jntInfoLayout.addWidget(collectJntNameBtn)

        #set the rigInfoLayout as a horizontal layout
        rigInfoLayout = QHBoxLayout()

        #add rigInfoLayout to the masterLayout
        masterLayout.addLayout(rigInfoLayout)

        #add a widget to the rigInfoLayout that gives a line of text to name the base.
        rigInfoLayout.addWidget(QLabel("Name base:"))

        #adds a single line text input for our name base (you can put text in here)
        self.nameBaseLineEdit = QLineEdit()

        self.nameBaseLineEdit.setValidator(QRegularExpressionValidator("[a-zA-Z_]+[0-9]*")) #any list of characters from a to z any amount of times
        
        #add the name base line edit widget to our rigInfoLayout
        rigInfoLayout.addWidget(self.nameBaseLineEdit)

        #horizontal layout for the controller size setting
        ctrlSizeLayout = QHBoxLayout()
        masterLayout.addLayout(ctrlSizeLayout)
        ctrlSizeLayout.addWidget(QLabel("Controller size:"))

        #number box for the controller size, starts at the rigger's default size
        self.ctrlSizeSpinBox = QDoubleSpinBox()
        self.ctrlSizeSpinBox.setRange(0.1, 1000)
        self.ctrlSizeSpinBox.setSingleStep(1)
        self.ctrlSizeSpinBox.setValue(self.rigger.controllerSize)
        ctrlSizeLayout.addWidget(self.ctrlSizeSpinBox)

        #horizontal layout for the controller thickness and color settings
        ctrlLookLayout = QHBoxLayout()
        masterLayout.addLayout(ctrlLookLayout)

        #number box for the curve line thickness
        ctrlLookLayout.addWidget(QLabel("Thickness:"))
        self.ctrlThicknessSpinBox = QDoubleSpinBox()
        self.ctrlThicknessSpinBox.setRange(1, 20)
        self.ctrlThicknessSpinBox.setSingleStep(0.5)
        self.ctrlThicknessSpinBox.setValue(self.rigger.controllerThickness)
        ctrlLookLayout.addWidget(self.ctrlThicknessSpinBox)

        #button that opens a color picker, the button itself shows the current color
        ctrlLookLayout.addWidget(QLabel("Color:"))
        self.ctrlColorBtn = QPushButton()
        self.ctrlColorBtn.clicked.connect(self.CtrlColorBtnClicked)
        ctrlLookLayout.addWidget(self.ctrlColorBtn)
        self.UpdateCtrlColorBtn()

        #this is the button to rig a limb that is clickable
        rigBtn = QPushButton("Rig Limb")
        rigBtn.clicked.connect(self.RigBtnClicked)
        #add this rigButton widget to our masterlayout 
        masterLayout.addWidget(rigBtn)


    def RigBtnClicked(self):
        try:
            self.rigger.nameBase = self.nameBaseLineEdit.text()
            self.rigger.controllerSize = self.ctrlSizeSpinBox.value()
            self.rigger.controllerThickness = self.ctrlThicknessSpinBox.value()
            self.rigger.RigLimb()
        except LimbRiggerException as e:
            QMessageBox.critical(self, "Failed to rig the limb.", f"{e}")

    #opens the color picker and saves the picked color for the controllers
    def CtrlColorBtnClicked(self):
        r, g, b = self.rigger.controllerColor
        pickedColor = QColorDialog.getColor(QColor.fromRgbF(r, g, b), self, "Controller Color")
        #isValid is False when the user presses cancel, so we keep the old color
        if pickedColor.isValid():
            self.rigger.controllerColor = (pickedColor.redF(), pickedColor.greenF(), pickedColor.blueF())
            self.UpdateCtrlColorBtn()

    #paints the color button with the current controller color
    def UpdateCtrlColorBtn(self):
        r, g, b = self.rigger.controllerColor
        self.ctrlColorBtn.setStyleSheet(f"background-color: rgb({int(r*255)}, {int(g*255)}, {int(b*255)});")

    #collects the information of the joint
    def CollectJntNameBtnClicked(self):
        try:
            self.rigger.CollectSelectionAsJnts() #collect the selected joints
            self.jntSelectionLineEdit.setText(f"{self.rigger.rootJnt},{self.rigger.midJnt},{self.rigger.endJnt}")
        except LimbRiggerException as e:
            #prevents it from collecting any information that might disturb/break the process of collecting selected joints.
            QMessageBox.critical(self, "Failed to collect joints.", f"{e}")




    #retrieve widget hash id 
    def GetWidgetHash(self):
        return "13944b0ad45ffad38f03dcf453803a923d0ede062f06d7494ad29e4968664c68"

#show the limb rigger widget
LimbRiggerWidget().show()