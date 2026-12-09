import importlib
import math
import re
import mayaRiggingTools.core.mayaWidget
importlib.reload(mayaRiggingTools.core.mayaWidget)        # pick up edits without restarting Maya
from mayaRiggingTools.core.mayaWidget import QMayaWidget

import maya.cmds as mc
import maya.mel as mel
from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QSlider, QLabel, QDoubleSpinBox, QCheckBox, QFrame, QLineEdit, QToolButton, QComboBox, QScrollArea
from PySide6.QtCore import Qt, Signal, QRegularExpression
from PySide6.QtGui import QRegularExpressionValidator

def get_selected_vertices():
    """Return (vertices, parentJoint) from the selection, or (None, None) with a warning if it's invalid.
    The selection can be vertices only, or one joint + vertices. parentJoint is None when no joint is selected."""
    sel = mc.ls(sl=True, fl=True) or []            # fl=True splits ranges like vtx[0:5] into single items
    if not sel:
        _warn("Nothing is selected. Please select vertices.")
        return None, None

    #an optional joint to parent the new joints under
    selJoints = mc.ls(sel, type="joint") or []
    if len(selJoints) > 1:
        _warn("Select only one joint to parent to.\nSelected joints: {}".format(", ".join(selJoints[:5])))
        return None, None
    parentJoint = selJoints[0] if selJoints else None

    rest = [s for s in sel if s not in selJoints]
    if not rest:
        _warn("No vertices selected. Select a joint first, then Shift+select the vertices.")
        return None, None

    verts = mc.filterExpand(rest, sm=31, ex=True) or []   # 31 = polygon vertices
    if len(verts) != len(rest):
        bad = [s for s in rest if s not in verts]
        _warn("Selection must be vertices (plus one optional joint).\nNot vertices: {}".format(", ".join(bad[:5])))
        return None, None

    return verts, parentJoint


def _warn(msg):
    mc.warning(msg.replace("\n", " "))                    # yellow line in the command line
    mc.confirmDialog(title="Invalid Selection", message=msg,
                     button=["OK"], icon="warning")       # popup the user can't miss

JOINT_RADIUS = 3.5
CONTROL_RADIUS = 4.0        # bigger than the joint so the circle is easy to click
CONTROL_COLOR = (255, 255, 0)   # 0-255 RGB, yellow

# the CVs of a mc.circle sit a bit outside the curve: radius 1 circle -> CVs 1.108194 from the center
CIRCLE_CV_DISTANCE = 1.108194


def set_control_color(ctrl, color):
    """Color a controller with a 0-255 RGB color using the shape's drawing override."""
    r, g, b = (c / 255.0 for c in color)                  # Maya wants 0-1
    for shape in mc.listRelatives(ctrl, shapes=True, type="nurbsCurve") or []:
        mc.setAttr(shape + ".overrideEnabled", 1)
        mc.setAttr(shape + ".overrideRGBColors", 1)       # use RGB instead of the color index palette
        mc.setAttr(shape + ".overrideColorRGB", r, g, b)


CONTROL_THICKNESS = 2.0        # line width of the controller curves (1 = Maya's normal thin line)


def set_control_thickness(ctrl, thickness):
    """Set how thick a controller's curve is drawn in the viewport."""
    for shape in mc.listRelatives(ctrl, shapes=True, type="nurbsCurve") or []:
        mc.setAttr(shape + ".lineWidth", thickness)


def set_eyebrow_control_thickness(thickness):
    """Change the line thickness of every eyebrow controller and group control already in the scene."""
    for ctrl in get_eyebrow_controls() + get_eyebrow_group_controls():
        set_control_thickness(ctrl, thickness)


def create_circle_control(jnt, name, radius=CONTROL_RADIUS, color=CONTROL_COLOR, thickness=CONTROL_THICKNESS,
                          rotation=(0.0, 0.0, 0.0), mirror_rotation=True, distance=0.0):
    """Make a circle controller at the joint that drives it, its shape tilted by `rotation` and pushed
    `distance` in front of the joint. Returns (offsetGroup, control)."""
    ctrl = mc.circle(name=name, normal=(0, 0, 1), radius=radius, constructionHistory=False)[0]  # faces the front view
    set_control_color(ctrl, color)
    set_control_thickness(ctrl, thickness)
    grp = mc.group(ctrl, name=ctrl + "_grp")              # offset group keeps the control's values at 0 (named after the real
                                                          # control name, in case Maya had to add a number to it)
    mc.matchTransform(grp, jnt, position=True)            # move the group (not the control) onto the joint
    rotate_curve_shape(ctrl, side_rotation(ctrl, rotation, mirror_rotation))   # tilt the circle shape (the control's channels stay at 0)
    set_control_distance(ctrl, distance)                  # push the circle out in front of the face
    mc.parentConstraint(ctrl, jnt, maintainOffset=True)   # moving/rotating the control moves the joint
    return grp, ctrl


def set_eyebrow_joint_radius(radius):
    """Resize every eyebrow joint already in the scene."""
    for jnt in get_eyebrow_joints():
        mc.setAttr(jnt + ".radius", radius)


JOINT_NAME = "eyebrow"                       # default for the Joint Name box: joints are named <name>_L_01_jnt
CONTROL_NAME = "eyebrow"                     # default for the Controller Name box: controllers are named <name>_L_01_ctrl
GROUP_NAME = "eyebrows"                      # default for the Group Name box: group controls are named <name>_L_group_ctrl
ROLE_ATTR = "eyebrowRigRole"                 # tag on every joint ("joint"), controller ("control") and group control ("group"), so they're found whatever they're named
PART_ATTR = "eyebrowRigPart"                 # the side/number part of the name ("L_01", "R", ...), kept when renaming


def tag_node(node, role, part):
    """Mark a joint/controller/group control so the tool can find and rename it, whatever it's called."""
    for attr, value in ((ROLE_ATTR, role), (PART_ATTR, part)):
        if not mc.attributeQuery(attr, node=node, exists=True):
            mc.addAttr(node, longName=attr, dataType="string")
        mc.setAttr(node + "." + attr, value, type="string")


def get_tag(node, attr):
    return mc.getAttr(node + "." + attr) if mc.attributeQuery(attr, node=node, exists=True) else None


def find_tagged(role, oldNamePattern):
    """Curves tagged with `role`, plus untagged ones matching the old fixed names (rigs made before renaming existed)."""
    tagged = [n for n in mc.ls("*." + ROLE_ATTR, objectsOnly=True) or [] if get_tag(n, ROLE_ATTR) == role]
    old = [n for n in mc.ls(oldNamePattern, type="transform") or [] if get_tag(n, ROLE_ATTR) is None]
    return [n for n in dict.fromkeys(tagged + old) if mc.listRelatives(n, shapes=True, type="nurbsCurve")]


def get_eyebrow_controls():
    """Every eyebrow circle controller in the scene (skips the _grp offset groups)."""
    return find_tagged("control", "eyebrow_*_ctrl*")


def get_eyebrow_joints(long=False):
    """Every eyebrow joint in the scene: tagged ones, plus untagged ones with the old fixed names."""
    tagged = [n for n in mc.ls("*." + ROLE_ATTR, objectsOnly=True, type="joint") or [] if get_tag(n, ROLE_ATTR) == "joint"]
    old = [n for n in mc.ls("eyebrow_*_jnt*", type="joint") or [] if get_tag(n, ROLE_ATTR) is None]   # trailing * catches eyebrow_01_jnt1
    joints = list(dict.fromkeys(tagged + old))
    return (mc.ls(joints, long=True) or []) if long else joints


def set_eyebrow_control_radius(radius):
    """Resize every eyebrow controller by moving its CVs, so the control's own channels stay at 0."""
    for ctrl in get_eyebrow_controls():
        cvs = mc.ls(ctrl + ".cv[*]", fl=True)
        positions = [mc.xform(cv, q=True, objectSpace=True, translation=True) for cv in cvs]
        #scale around the circle's own center (it may sit in front of the joint with Controller Distance)
        cx, cy, cz = (sum(p[n] for p in positions) / len(positions) for n in range(3))
        avgDistance = sum(math.dist(p, (cx, cy, cz)) for p in positions) / len(positions)
        if avgDistance == 0:
            continue

        currentRadius = avgDistance / CIRCLE_CV_DISTANCE
        scale = radius / currentRadius
        for cv, (x, y, z) in zip(cvs, positions):
            mc.xform(cv, objectSpace=True, translation=(cx + (x - cx) * scale, cy + (y - cy) * scale, cz + (z - cz) * scale))
    update_group_control_shapes(radius)                   # keep the group borders snug around the resized circles


def set_eyebrow_control_color(color):
    """Recolor every eyebrow controller (the circles) already in the scene."""
    for ctrl in get_eyebrow_controls():
        set_control_color(ctrl, color)


def set_group_control_color(color, right_color=None):
    """Recolor every eyebrow group control already in the scene.
    With right_color, the right-side group control (-X) gets that color and the rest get `color`."""
    for ctrl in get_eyebrow_group_controls():
        useRight = right_color is not None and is_right_side(ctrl)
        set_control_color(ctrl, right_color if useRight else color)


MIRROR_CENTER_TOLERANCE = 0.001   # vertices this close to X = 0 are on the center line and don't get a mirror copy


GROUP_CONTROL_PADDING = 1.3                  # distance from each joint to the border, in Controller Sizes (1 = touching the circles)
GROUP_CONTROL_DISTANCE = 4.0                 # default for the Group Distance slider: how far the flat border sits in front of the front-most controller (+Z)
GROUP_BORDER_ARC_STEP = 20                   # degrees between points on the rounded parts of the border
GROUP_BORDER_MIN_MITER = 0.5                 # stops the inner bends of the border from shooting out on sharp brows


def get_eyebrow_group_controls():
    """Every eyebrow group control (the flat border around a set of eyebrow controllers) in the scene."""
    return find_tagged("group", "eyebrows*group_ctrl*")   # old names: eyebrows_group_ctrl, eyebrows_L_group_ctrl, ...


def control_part(ctrl):
    """The side/number part of a controller's name, e.g. "L_01" for eyebrow_L_01_ctrl."""
    part = get_tag(ctrl, PART_ATTR)
    if part is None:
        match = re.search(r"_((?:[LRC]_)?\d+)_ctrl\d*$", ctrl)   # untagged rig from before renaming existed
        part = match.group(1) if match else ctrl
    return part


def group_part(groupCtrl):
    """The side part of a group control's name: "L", "R" or "" (no mirroring)."""
    part = get_tag(groupCtrl, PART_ATTR)
    if part is None:
        part = "L" if "_L_" in groupCtrl else "R" if "_R_" in groupCtrl else ""
    return part


def control_name(base, part):
    return "{}_{}_ctrl".format(base, part)


def group_control_name(base, part):
    return "{}_{}_group_ctrl".format(base, part) if part else "{}_group_ctrl".format(base)


def rename_with_offset(node, newName):
    """Rename a control and its _grp offset group to match. Returns the control's new name."""
    parent = mc.listRelatives(node, parent=True)
    newNode = mc.rename(node, newName)
    if parent and parent[0].endswith("_grp"):
        mc.rename(parent[0], newNode + "_grp")
    return newNode


def rename_eyebrow_controls(base):
    """Rename every eyebrow controller (and its offset group) to <base>_<side/number>_ctrl."""
    for ctrl in get_eyebrow_controls():
        part = control_part(ctrl)
        tag_node(rename_with_offset(ctrl, control_name(base, part)), "control", part)


def joint_part(jnt):
    """The side/number part of a joint's name, e.g. "L_01" for eyebrow_L_01_jnt."""
    part = get_tag(jnt, PART_ATTR)
    if part is None:
        match = re.search(r"_((?:[LRC]_)?\d+)_jnt\d*$", jnt)   # untagged rig from before renaming existed
        part = match.group(1) if match else jnt.split("|")[-1]
    return part


def joint_name(base, part):
    return "{}_{}_jnt".format(base, part)


def rename_eyebrow_joints(base):
    """Rename every eyebrow joint to <base>_<side/number>_jnt (and its parent constraint to match).
    The skin, weights and ngSkinTools layers follow the joints, so nothing else needs updating."""
    for jnt in get_eyebrow_joints(long=True):
        part = joint_part(jnt)
        newJnt = mc.rename(jnt, joint_name(base, part))
        tag_node(newJnt, "joint", part)
        for con in mc.listRelatives(newJnt, type="parentConstraint", fullPath=True) or []:
            mc.rename(con, newJnt.split("|")[-1] + "_parentConstraint1")


def rename_group_controls(base):
    """Rename every eyebrow group control (and its offset group) to <base>[_<side>]_group_ctrl."""
    for groupCtrl in get_eyebrow_group_controls():
        part = group_part(groupCtrl)
        tag_node(rename_with_offset(groupCtrl, group_control_name(base, part)), "group", part)


def border_outline(points, padding):
    """A rounded border around 2D points, `padding` away from them everywhere.
    It runs along the brow line (points ordered across the face) on both sides, so it bends
    with the controllers instead of cutting straight across, with round caps at the end controllers."""
    chain = []
    for p in sorted(points, key=lambda p: p[0]):          # brow line, ordered across the face
        if not chain or math.hypot(p[0] - chain[-1][0], p[1] - chain[-1][1]) > 1e-6:
            chain.append(p)
    if len(chain) == 1:                                   # one controller -> plain circle
        cx, cy = chain[0]
        return [(cx + padding * math.cos(math.radians(a)), cy + padding * math.sin(math.radians(a)))
                for a in range(0, 360, GROUP_BORDER_ARC_STEP)]

    #walk along the brow and back again, keeping the border on the right-hand side:
    #going across = the lower edge, coming back = the upper edge, turning around = the end caps
    loop = chain + chain[-2:0:-1]
    count = len(loop)
    outline = []
    for i in range(count):
        prev, cur, nxt = loop[i - 1], loop[i], loop[(i + 1) % count]
        inAngle = math.atan2(cur[1] - prev[1], cur[0] - prev[0])
        outAngle = math.atan2(nxt[1] - cur[1], nxt[0] - cur[0])
        turn = (outAngle - inAngle + math.pi) % (2 * math.pi) - math.pi
        if abs(abs(turn) - math.pi) < 1e-3:               # end of the brow: turn all the way around
            turn = math.pi
        startSide = inAngle - math.pi / 2                 # right-hand side of the incoming direction

        if turn > 1e-3:
            #bending away from this side: round corner around the controller
            steps = max(1, int(math.degrees(turn) / GROUP_BORDER_ARC_STEP))
            for s_ in range(steps + 1):
                a = startSide + turn * s_ / steps
                outline.append((cur[0] + padding * math.cos(a), cur[1] + padding * math.sin(a)))
        else:
            #bending toward this side (or straight): one point tucked in, still `padding` from both edges
            a = startSide + turn / 2
            distance = padding / max(math.cos(turn / 2), GROUP_BORDER_MIN_MITER)
            outline.append((cur[0] + distance * math.cos(a), cur[1] + distance * math.sin(a)))
    return outline


def get_flat_border(positions, control_radius, distance=GROUP_CONTROL_DISTANCE):
    """The flat border around the given world positions (the eyebrow controllers).
    Returns (center, outline): center is in world space, outline is a list of (x, y, 0) points relative to it.
    Every point has the same Z, so the border is a flat shape facing the front view, `distance` in front of the face."""
    center = [sum(p[0] for p in positions) / len(positions),
              sum(p[1] for p in positions) / len(positions),
              max(p[2] for p in positions) + distance]
    outline2d = border_outline([(p[0] - center[0], p[1] - center[1]) for p in positions],
                               control_radius * GROUP_CONTROL_PADDING)
    return center, [(x, y, 0.0) for x, y in outline2d]


def get_group_border_controls(groupCtrl):
    """The eyebrow controllers a group control's border goes around: the ones under it, minus the
    center-line controllers when it belongs to one side (they're parented to it but sit between the brows)."""
    descendants = mc.listRelatives(groupCtrl, allDescendents=True, type="transform", fullPath=True) or []
    controls = [d for d in descendants if mc.listRelatives(d, shapes=True, type="nurbsCurve")]
    isSide = group_part(groupCtrl) in ("L", "R")
    if isSide:
        offCenter = [c for c in controls
                     if abs(mc.xform(c, q=True, worldSpace=True, translation=True)[0]) > MIRROR_CENTER_TOLERANCE]
        controls = offCenter or controls
    return controls


GROUP_ROTATION_ATTR = "curveRotate"          # extra attribute on each group control remembering how its curve shape is rotated


def is_right_side(groupCtrl):
    """True for the group control on the character's right (-X), which gets the mirrored rotation."""
    return mc.xform(groupCtrl, q=True, worldSpace=True, rotatePivot=True)[0] < -MIRROR_CENTER_TOLERANCE


def side_rotation(groupCtrl, rotation, mirror=True):
    """The rotation for this control: as given on the left/center, mirrored across X on the right
    (Y and Z flipped) so both brows tilt the same way. With mirror=False every side gets the same rotation."""
    return mirror_rotation_value(rotation) if mirror and is_right_side(groupCtrl) else tuple(rotation)


def mirror_rotation_value(rotation):
    """A rotation mirrored across X (left <-> right): X stays, Y and Z flip."""
    rx, ry, rz = rotation
    return (rx, -ry, -rz)


def find_mirror_control(ctrl):
    """The eyebrow controller on the other side of the face that matches `ctrl`, or None.
    Matches by name first (eyebrow_L_03_ctrl <-> eyebrow_R_03_ctrl), then by position (same spot with X flipped)."""
    for a, b in (("_L_", "_R_"), ("_R_", "_L_")):
        if a in ctrl:
            other = ctrl.replace(a, b, 1)
            if mc.objExists(other):
                return other
    x, y, z = mc.xform(ctrl, q=True, worldSpace=True, translation=True)
    if abs(x) <= MIRROR_CENTER_TOLERANCE:
        return None                                       # center controller - it's its own mirror
    for other in get_eyebrow_controls():
        ox, oy, oz = mc.xform(other, q=True, worldSpace=True, translation=True)
        if math.dist((ox, oy, oz), (-x, y, z)) < 0.01:
            return other
    return None


def get_curve_rotation(groupCtrl):
    """The rotation (degrees XYZ) the group control's curve shape currently has. (0, 0, 0) if never rotated."""
    if not mc.attributeQuery(GROUP_ROTATION_ATTR, node=groupCtrl, exists=True):
        return (0.0, 0.0, 0.0)
    return tuple(mc.getAttr(groupCtrl + "." + GROUP_ROTATION_ATTR)[0])


def store_curve_rotation(groupCtrl, rotation):
    if not mc.attributeQuery(GROUP_ROTATION_ATTR, node=groupCtrl, exists=True):
        mc.addAttr(groupCtrl, longName=GROUP_ROTATION_ATTR, attributeType="double3")
        for axis in "XYZ":
            mc.addAttr(groupCtrl, longName=GROUP_ROTATION_ATTR + axis, attributeType="double", parent=GROUP_ROTATION_ATTR)
    mc.setAttr(groupCtrl + "." + GROUP_ROTATION_ATTR, *rotation, type="double3")


def rotation_matrix(rotation):
    """World rotation matrix for (x, y, z) degrees, rotated in X, then Y, then Z."""
    import maya.api.OpenMaya as om
    return om.MEulerRotation(*(math.radians(a) for a in rotation)).asMatrix()


def rotate_points(points, pivot, matrix):
    """Rotate world-space points around `pivot` with `matrix`."""
    import maya.api.OpenMaya as om
    result = []
    for p in points:
        v = om.MVector(p[0] - pivot[0], p[1] - pivot[1], p[2] - pivot[2]) * matrix
        result.append((pivot[0] + v.x, pivot[1] + v.y, pivot[2] + v.z))
    return result


def get_cv_positions(curve):
    cvs = mc.ls(curve + ".cv[*]", fl=True)
    return cvs, [mc.xform(cv, q=True, worldSpace=True, translation=True) for cv in cvs]


def set_cv_positions(cvs, positions):
    for cv, pos in zip(cvs, positions):
        mc.xform(cv, worldSpace=True, translation=pos)


def create_group_control(name, controls, border_controls, control_radius, color, thickness,
                         distance=GROUP_CONTROL_DISTANCE, rotation=(0.0, 0.0, 0.0), part=""):
    """Make a closed, smooth, flat NURBS border around `border_controls`, in front of the face, tilted by `rotation`,
    and put `controls` under it so moving/rotating/scaling it moves that whole eyebrow. Returns (offsetGroup, control)."""
    positions = [control_front_position(c) for c in border_controls]
    center, outline = get_flat_border(positions, control_radius, distance)
    count = len(outline)
    #closed (periodic) cubic curve: repeat the first 3 points at the end and use matching knots
    ctrl = mc.curve(name=name, degree=3, periodic=True, point=outline + outline[:3], knot=list(range(-2, count + 3)))
    ctrl = mc.rename(ctrl, name)                          # mc.curve can ignore the name on some versions
    tag_node(ctrl, "group", part)
    set_control_color(ctrl, color)
    set_control_thickness(ctrl, thickness)
    grp = mc.group(ctrl, name=ctrl + "_grp")              # offset group keeps the control's values at 0
    mc.xform(grp, worldSpace=True, translation=center)

    #tilt the curve shape (not the control's channels, so they stay at 0)
    rotation = side_rotation(ctrl, rotation)
    if any(rotation):
        cvs, cvPositions = get_cv_positions(ctrl)
        set_cv_positions(cvs, rotate_points(cvPositions, center, rotation_matrix(rotation)))
    store_curve_rotation(ctrl, rotation)

    for c in controls:
        ctrlGrp = mc.listRelatives(c, parent=True)[0]     # each controller's own offset group
        mc.parent(ctrlGrp, ctrl)                          # keeps its world position
    return grp, ctrl


def update_group_control_shapes(control_radius):
    """Re-fit every group control's border to the controllers under it (e.g. after the Controller Size changes).
    The border keeps its distance from the face and its rotation. Only the CVs move, so the group control's
    own channels and its world position stay the same."""
    for groupCtrl in get_eyebrow_group_controls():
        controls = get_group_border_controls(groupCtrl)
        if not controls:
            continue
        positions = [mc.xform(c, q=True, worldSpace=True, translation=True) for c in controls]
        center, outline = get_flat_border(positions, control_radius)   # only X/Y are used
        cvs = mc.ls(groupCtrl + ".cv[*]", fl=True)
        if len(cvs) != len(outline):
            continue                                      # controllers were moved into a new shape - leave it alone
        pivot = mc.xform(groupCtrl, q=True, worldSpace=True, rotatePivot=True)
        planeCenter = (center[0], center[1], pivot[2])    # stay at the distance it's already at
        flat = [(planeCenter[0] + x, planeCenter[1] + y, planeCenter[2]) for x, y, _ in outline]
        set_cv_positions(cvs, rotate_points(flat, planeCenter, rotation_matrix(get_curve_rotation(groupCtrl))))
        mc.xform(groupCtrl, worldSpace=True, pivots=planeCenter)


def set_group_control_distance(distance):
    """Move every group control's border to `distance` in front of the front-most controller under it.
    The whole border slides forward/back (keeping its rotation). Only the CVs and the pivot move - the group
    control's channels stay as they are and the eyebrow controllers under it don't move."""
    for groupCtrl in get_eyebrow_group_controls():
        controls = get_group_border_controls(groupCtrl)
        if not controls:
            continue
        planeZ = max(control_front_position(c)[2] for c in controls) + distance   # in front of the front-most circle
        pivot = mc.xform(groupCtrl, q=True, worldSpace=True, rotatePivot=True)
        shift = planeZ - pivot[2]
        cvs, cvPositions = get_cv_positions(groupCtrl)
        set_cv_positions(cvs, [(x, y, z + shift) for x, y, z in cvPositions])
        mc.xform(groupCtrl, worldSpace=True, pivots=(pivot[0], pivot[1], planeZ))


CONTROL_DISTANCE = 0.0                       # default for the Controller Distance slider: how far each circle sits in front of its joint (+Z)
CONTROL_DISTANCE_ATTR = "curveDistance"      # extra attribute on each controller remembering how far its circle was pushed forward


def get_control_distance(ctrl):
    """How far the controller's circle sits in front of its joint. 0 if it was never pushed forward."""
    if not mc.attributeQuery(CONTROL_DISTANCE_ATTR, node=ctrl, exists=True):
        return 0.0
    return mc.getAttr(ctrl + "." + CONTROL_DISTANCE_ATTR)


def set_control_distance(ctrl, distance):
    """Slide a controller's circle to `distance` in front of its joint (+Z). Only the CVs move - the pivot stays
    on the joint, so rotating the control still turns the joint in place, and the joint itself doesn't move."""
    shift = distance - get_control_distance(ctrl)
    if shift:
        cvs, positions = get_cv_positions(ctrl)
        set_cv_positions(cvs, [(x, y, z + shift) for x, y, z in positions])
    if not mc.attributeQuery(CONTROL_DISTANCE_ATTR, node=ctrl, exists=True):
        mc.addAttr(ctrl, longName=CONTROL_DISTANCE_ATTR, attributeType="double")
    mc.setAttr(ctrl + "." + CONTROL_DISTANCE_ATTR, distance)


def set_eyebrow_control_distance(distance):
    """Slide every eyebrow controller's circle to `distance` in front of its joint."""
    for ctrl in get_eyebrow_controls():
        set_control_distance(ctrl, distance)


def control_front_position(ctrl):
    """Where the controller's circle actually is: its joint position, pushed forward by its Controller Distance."""
    x, y, z = mc.xform(ctrl, q=True, worldSpace=True, translation=True)
    return [x, y, z + get_control_distance(ctrl)]


def rotate_curve_shape(curve, rotation):
    """Turn a control's curve shape to `rotation` (degrees XYZ) around its middle (the pivot, pushed forward
    by any Controller Distance). Only the CVs move, so the control's channels stay at 0 and nothing under it
    moves. The rotation is remembered on the control."""
    old = get_curve_rotation(curve)
    if tuple(old) != tuple(rotation):
        #undo the old rotation, then apply the new one (so the result doesn't depend on how many steps it took)
        change = rotation_matrix(old).inverse() * rotation_matrix(rotation)
        pivot = mc.xform(curve, q=True, worldSpace=True, rotatePivot=True)
        pivot = (pivot[0], pivot[1], pivot[2] + get_control_distance(curve))   # spin the circle in place, wherever it sits
        cvs, cvPositions = get_cv_positions(curve)
        set_cv_positions(cvs, rotate_points(cvPositions, pivot, change))
    store_curve_rotation(curve, rotation)


def set_group_control_rotation(rotation):
    """Rotate every group control's curve shape to `rotation` (degrees XYZ) around its pivot.
    The right side gets the mirrored rotation. The eyebrow controllers under it don't move."""
    for groupCtrl in get_eyebrow_group_controls():
        rotate_curve_shape(groupCtrl, side_rotation(groupCtrl, rotation))


def set_eyebrow_control_rotation(rotation, mirror=True):
    """Rotate every eyebrow controller's circle to `rotation` (degrees XYZ) around its joint.
    With mirror on, the right side gets the mirrored rotation. The joints don't move."""
    for ctrl in get_eyebrow_controls():
        rotate_curve_shape(ctrl, side_rotation(ctrl, rotation, mirror))


def set_single_control_rotation(ctrl, rotation, mirror=True):
    """Rotate one eyebrow controller's circle to `rotation`. With mirror on, its partner on the other
    side of the face gets the mirrored rotation too. Returns the partner that was rotated (or None)."""
    rotate_curve_shape(ctrl, rotation)
    partner = find_mirror_control(ctrl) if mirror else None
    if partner:
        rotate_curve_shape(partner, mirror_rotation_value(rotation))
    return partner


def mirror_control_shape(ctrl):
    """Copy a controller's circle onto its partner on the other side of the face, mirrored across X.
    The actual CV positions are copied (so rotation, size and hand-edited CVs all carry over), and the partner
    remembers the mirrored rotation. Only the partner's CVs move - its channels and its joint don't.
    Returns the partner, or None if there isn't one (or the curves don't match)."""
    partner = find_mirror_control(ctrl)
    if not partner:
        return None
    cvs, positions = get_cv_positions(ctrl)
    partnerCvs = mc.ls(partner + ".cv[*]", fl=True)
    if len(cvs) != len(partnerCvs):
        return None
    pivot = mc.xform(ctrl, q=True, worldSpace=True, rotatePivot=True)
    partnerPivot = mc.xform(partner, q=True, worldSpace=True, rotatePivot=True)
    #same offset from the joint, with X flipped
    set_cv_positions(partnerCvs, [(partnerPivot[0] - (x - pivot[0]), partnerPivot[1] + (y - pivot[1]), partnerPivot[2] + (z - pivot[2]))
                                  for x, y, z in positions])
    store_curve_rotation(partner, mirror_rotation_value(get_curve_rotation(ctrl)))
    #the CVs above already carry the distance - just record it on the partner
    if not mc.attributeQuery(CONTROL_DISTANCE_ATTR, node=partner, exists=True):
        mc.addAttr(partner, longName=CONTROL_DISTANCE_ATTR, attributeType="double")
    mc.setAttr(partner + "." + CONTROL_DISTANCE_ATTR, get_control_distance(ctrl))
    return partner


def create_joint_with_control(baseName, pos, parentJoint, joint_radius, control_radius, control_color, control_thickness=CONTROL_THICKNESS,
                              control_rotation=(0.0, 0.0, 0.0), mirror_rotation=True, control_distance=0.0,
                              control_base=CONTROL_NAME, joint_base=JOINT_NAME):
    """Make one joint at pos (optionally parented), named <joint_base>_<side/number>_jnt, plus its circle
    controller, named <control_base>_<side/number>_ctrl. Returns (joint, control)."""
    part = baseName[len("eyebrow_"):]                     # eyebrow_L_01 -> L_01
    mc.select(clear=True)                                 # otherwise the joint parents under whatever is selected
    jnt = mc.joint(name=joint_name(joint_base, part), position=pos, radius=joint_radius)
    if parentJoint:
        jnt = mc.parent(jnt, parentJoint)[0]              # keeps its world position
    tag_node(jnt, "joint", part)
    grp, ctrl = create_circle_control(jnt, control_name(control_base, part), control_radius, control_color, control_thickness,
                                      control_rotation, mirror_rotation, control_distance)
    tag_node(ctrl, "control", part)
    return jnt, ctrl


def find_skin_cluster(mesh):
    """Return the skinCluster on a mesh, or None if it isn't skinned."""
    skins = mc.ls(mc.listHistory(mesh) or [], type="skinCluster")
    return skins[0] if skins else None


def interactive_bind_parent_joint(parentJoint, meshes):
    """Bind the parent joint to the meshes with Maya's Interactive Bind Skin (Skin > Interactive Bind Skin),
    which also switches to the Interactive Skin Bind Tool so you can adjust the volumes.
    Meshes that are already skinned are skipped, since Maya can't bind them a second time.
    Returns the meshes that were bound."""
    unskinned = [m for m in meshes if not find_skin_cluster(m)]
    for m in meshes:
        if m not in unskinned:
            print("Skipped interactive bind on {} - it's already skinned ({}).".format(m, find_skin_cluster(m)))
    if not unskinned:
        return []

    mc.select([parentJoint] + unskinned)                  # Interactive Bind Skin works on the current selection
    mel.eval("InteractiveBindSkin")                       # same as Skin > Interactive Bind Skin, uses its option box settings
    return unskinned


WEIGHT_REACH = 1.0             # default for the Weight Reach slider: 1 = each joint reaches as far as the joint spacing


def build_brow_chains(joints, positions):
    """Group the eyebrow joints into brows and order each brow along X (inner to outer, or outer to inner).
    Left (+X) and right (-X) joints become separate brows; center joints are shared by both.
    Returns a list of chains, each a list of indices into `joints`."""
    left = [k for k, p in enumerate(positions) if p[0] > MIRROR_CENTER_TOLERANCE]
    right = [k for k, p in enumerate(positions) if p[0] < -MIRROR_CENTER_TOLERANCE]
    center = [k for k, p in enumerate(positions) if abs(p[0]) <= MIRROR_CENTER_TOLERANCE]
    chains = [sorted(side + center, key=lambda k: positions[k][0]) for side in (left, right) if side]
    return chains or [sorted(center, key=lambda k: positions[k][0])]


def get_weight_radius(joints, fallback):
    """The average spacing between neighbouring joints along each brow, so every joint gets the same reach.
    Falls back to `fallback` when there's only one joint per brow."""
    positions = [mc.xform(j, q=True, worldSpace=True, translation=True) for j in joints]
    gaps = []
    for chain in build_brow_chains(joints, positions):
        gaps += [math.dist(positions[chain[i]], positions[chain[i + 1]]) for i in range(len(chain) - 1)]
    return sum(gaps) / len(gaps) if gaps else fallback


def closest_on_chain(vPos, chain, positions):
    """Closest point on the brow line (the joints joined up in order).
    Returns (distance, u) where u is the position along the brow: 0 = first joint, 1 = second joint,
    1.5 = halfway between the second and third, and so on."""
    if len(chain) == 1:
        return math.dist(vPos, positions[chain[0]]), 0.0
    best = None
    for i in range(len(chain) - 1):
        A, B = positions[chain[i]], positions[chain[i + 1]]
        AB = [B[n] - A[n] for n in range(3)]
        lengthSq = sum(c * c for c in AB)
        t = 0.0
        if lengthSq > 0:
            t = sum((vPos[n] - A[n]) * AB[n] for n in range(3)) / lengthSq
            t = min(max(t, 0.0), 1.0)
        d = math.dist(vPos, [A[n] + AB[n] * t for n in range(3)])
        if best is None or d < best[0]:
            best = (d, i + t)
    return best


SMOOTH_ITERATIONS = 5          # default for the Smooth Iterations slider (0 = no smoothing)


def get_vertex_neighbours(mesh):
    """For every vertex of the mesh, the indices of the vertices connected to it by an edge."""
    import maya.api.OpenMaya as om
    sel = om.MSelectionList()
    sel.add(mesh)
    dag = sel.getDagPath(0)
    dag.extendToShape()
    it = om.MItMeshVertex(dag)
    neighbours = []
    while not it.isDone():
        neighbours.append(list(it.getConnectedVertices()))
        it.next()
    return neighbours


def smooth_eyebrow_weights(mesh, joints, jointWeights, mask, iterations):
    """Smooth the eyebrow weights across the mesh surface, like Maya's Smooth Skin Weights but on our data.
    Each pass blends every vertex halfway towards the average of its neighbours, so the hand-off between
    eyebrow joints and the fade into the rest of the face both get softer with every pass.
    Works on how much each joint pulls each vertex (weight x mask), then splits that back into weights + mask.
    Returns (jointWeights, mask)."""
    if iterations <= 0:
        return jointWeights, mask

    neighbours = get_vertex_neighbours(mesh)
    vertCount = len(mask)
    amounts = {j: [w[v] * mask[v] for v in range(vertCount)] for j, w in jointWeights.items()}

    #only touch the eyebrow area, growing by one ring per pass (much faster than the whole mesh)
    active = {v for v in range(vertCount) if mask[v] > 0}
    for _ in range(int(iterations)):
        active |= {n for v in active for n in neighbours[v]}
        for j, old in amounts.items():
            new = list(old)
            for v in active:
                nb = neighbours[v]
                if nb:
                    new[v] = 0.5 * old[v] + 0.5 * sum(old[n] for n in nb) / len(nb)
            amounts[j] = new

    #split back into joint weights (adding up to 1) and the mask (total eyebrow pull)
    newMask = [0.0] * vertCount
    newWeights = {j: [0.0] * vertCount for j in joints}
    for v in active:
        total = sum(amounts[j][v] for j in joints)
        if total <= 1e-6:
            continue
        newMask[v] = min(total, 1.0)
        for j in joints:
            newWeights[j][v] = amounts[j][v] / total
    return newWeights, newMask


def compute_eyebrow_weights(mesh, joints, radius, hasOtherInfluences):
    """Work out the eyebrow weights for every vertex of the mesh.
    The brow is split evenly between its joints: each joint gets the same-sized share of the brow line,
    100% on the joint itself, fading smoothly to 0% at its neighbours (50/50 exactly halfway), whatever
    the actual distance between the joints is. Across the brow the weight fades out evenly over `radius`.
    Returns (jointWeights, mask):
      jointWeights - {joint: [weight per vertex]}, adding up to 1 across the eyebrow joints on each vertex
      mask         - [0-1 per vertex], how much the eyebrow joints take over."""
    positions = [mc.xform(j, q=True, worldSpace=True, translation=True) for j in joints]
    chains = build_brow_chains(joints, positions)
    flat = mc.xform(mesh + ".vtx[*]", q=True, worldSpace=True, translation=True)
    vertPositions = [flat[i:i + 3] for i in range(0, len(flat), 3)]

    jointWeights = {j: [0.0] * len(vertPositions) for j in joints}
    mask = [0.0] * len(vertPositions)
    for index, vPos in enumerate(vertPositions):
        #which brow is this vertex on, and where along it
        distFromBrow, u, chain = min((closest_on_chain(vPos, c, positions) + (c,) for c in chains),
                                     key=lambda r: r[0])
        if distFromBrow >= radius:
            continue                                      # outside the reach of every joint

        #even split along the brow: smooth hat on each joint, one joint-step wide on each side.
        #these always add up to exactly 1 and every joint gets the same share of the brow
        for k, jointIndex in enumerate(chain):
            step = abs(u - k)
            if step < 1.0:
                jointWeights[joints[jointIndex]][index] += 0.5 * (1 + math.cos(math.pi * step))

        #smooth, even falloff away from the brow line: 1 on the line, 0 at the edge of the reach.
        #the fade is stretched over the whole reach, so a bigger Weight Reach = a longer, softer fade
        mask[index] = 0.5 * (1 + math.cos(math.pi * distFromBrow / radius)) if hasOtherInfluences else 1.0
    return jointWeights, mask


def weight_eyebrow_joints(joints, meshes, fallbackRadius, reach=WEIGHT_REACH, smooth_iterations=SMOOTH_ITERATIONS):
    """Give the eyebrow joints real weight on each mesh, so moving a controller moves the brow.
    The joints are added to the skin if the bind left them out. Returns how many vertices got eyebrow weight."""
    weighted = 0
    for mesh in meshes:
        skin = find_skin_cluster(mesh)
        if not skin:
            continue
        influences = mc.ls(mc.skinCluster(skin, query=True, influence=True) or [], long=True)
        missing = [j for j in joints if mc.ls(j, long=True)[0] not in influences]
        if missing:
            mc.skinCluster(skin, edit=True, addInfluence=missing, weight=0, lockWeights=False)
            influences = mc.ls(mc.skinCluster(skin, query=True, influence=True) or [], long=True)

        jointLong = set(mc.ls(joints, long=True))
        hasOthers = any(inf not in jointLong for inf in influences)
        radius = get_weight_radius(joints, fallbackRadius) * reach    # Weight Reach slider scales the area
        jointWeights, mask = compute_eyebrow_weights(mesh, joints, radius, hasOthers)
        jointWeights, mask = smooth_eyebrow_weights(mesh, joints, jointWeights, mask, smooth_iterations)

        for index, falloff in enumerate(mask):
            if falloff <= 0.0:
                continue
            values = [(j, w[index] * falloff) for j, w in jointWeights.items()]
            #influences not listed (like the head joint) keep their share of what's left (1 - falloff)
            mc.skinPercent(skin, "{}.vtx[{}]".format(mesh, index), transformValue=values)
            weighted += 1
        mc.skinCluster(skin, edit=True, forceNormalizeWeights=True)   # every vertex adds up to exactly 100%
    return weighted


EYEBROW_LAYER_NAME = "Eyebrows"
BASE_LAYER_NAME = "Base Weights"


def load_ngskintools():
    """Return the ngSkinTools2 api module (loading the plugin if needed), or None if it isn't installed."""
    try:
        from ngSkinTools2 import api as ngst
        from ngSkinTools2.api import plugin as ngstPlugin
        ngstPlugin.load_plugin()
        return ngst if ngstPlugin.is_plugin_loaded() else None
    except Exception as e:
        print("ngSkinTools2 not available ({}), so no Eyebrows layer was made.".format(e))
        return None


def create_eyebrow_layer(ngst, mesh, joints, parentJoint):
    """Split the mesh's current skinning into two ngSkinTools layers:
      Base Weights - everything except the eyebrow joints
      Eyebrows     - only the eyebrow joints, with a mask showing where they take over
    Together they give exactly the same result as the skin had before, but now the eyebrows can be
    painted, masked, faded or turned off on their own. Returns the Eyebrows layer, or None."""
    skin = find_skin_cluster(mesh)
    layers = ngst.init_layers(skin)                       # switch on ngSkinTools layers for this skin
    if layers.list():
        print("{} already has ngSkinTools layers, so no Eyebrows layer was made.".format(mesh))
        return None

    base = layers.add(BASE_LAYER_NAME)                    # filled from the skin's current weights
    vertCount = mc.polyEvaluate(mesh, vertex=True)

    #each joint's index in the skin cluster
    indexByJoint = get_influence_indices(layers)
    eyebrowIdx = [indexByJoint[mc.ls(j, long=True)[0]] for j in joints if mc.ls(j, long=True)[0] in indexByJoint]
    otherIdx = [i for i in indexByJoint.values() if i not in eyebrowIdx]
    parentIdx = indexByJoint.get(mc.ls(parentJoint, long=True)[0]) if parentJoint else None
    if not eyebrowIdx:
        print("The eyebrow joints aren't bound to {}, so no Eyebrows layer was made.".format(mesh))
        return None

    def read(layer, idx):
        weights = layer.get_weights(idx)
        return weights if len(weights) == vertCount else [0.0] * vertCount   # unused influence -> empty list

    current = {idx: read(base, idx) for idx in eyebrowIdx + otherIdx}
    eyebrowTotal = [sum(current[idx][v] for idx in eyebrowIdx) for v in range(vertCount)]

    #Eyebrows layer: eyebrow joints only (scaled to add up to 1), mask = how much the eyebrows had
    eyebrows = layers.add(EYEBROW_LAYER_NAME, force_empty=True)
    for idx in eyebrowIdx:
        eyebrows.set_weights(idx, [current[idx][v] / eyebrowTotal[v] if eyebrowTotal[v] > 0 else 0.0
                                   for v in range(vertCount)])
    eyebrows.set_weights(ngst.NamedPaintTarget.MASK, [min(max(t, 0.0), 1.0) for t in eyebrowTotal])

    #Base Weights layer: same weights with the eyebrow joints taken out (rest scaled back up to 1)
    for idx in eyebrowIdx:
        base.set_weights(idx, [0.0] * vertCount)
    for idx in otherIdx:
        newWeights = []
        for v in range(vertCount):
            rest = 1.0 - eyebrowTotal[v]
            if rest > 1e-6:
                newWeights.append(current[idx][v] / rest)
            else:
                newWeights.append(1.0 if idx == parentIdx else 0.0)   # vertex was 100% eyebrow - base falls back to the parent joint
        base.set_weights(idx, newWeights)
    return eyebrows


def get_influence_indices(layers):
    """{long joint name: logical index in the skin cluster} for an ngSkinTools Layers object."""
    result = {}
    for info in layers.list_influences():
        longName = (mc.ls(info.path_name(), long=True) or [None])[0]
        result[longName] = info.logicalIndex
    return result


def add_eyebrow_layer_on_top(ngst, mesh, joints, fallbackRadius, reach=WEIGHT_REACH, smooth_iterations=SMOOTH_ITERATIONS):
    """For a mesh that already uses ngSkinTools layers: add an Eyebrows layer on top of the existing ones,
    filled with the eyebrow joint weights, and a mask that fades out away from the brow.
    The layers underneath aren't changed. Returns how many vertices got eyebrow weight."""
    skin = find_skin_cluster(mesh)
    influences = mc.ls(mc.skinCluster(skin, query=True, influence=True) or [], long=True)
    missing = [j for j in joints if mc.ls(j, long=True)[0] not in influences]
    if missing:
        mc.skinCluster(skin, edit=True, addInfluence=missing, weight=0, lockWeights=False)

    layers = ngst.init_layers(skin)                       # already attached, this just gets the Layers object
    indexByJoint = get_influence_indices(layers)
    jointLong = set(mc.ls(joints, long=True))
    hasOthers = any(name not in jointLong for name in indexByJoint)

    radius = get_weight_radius(joints, fallbackRadius) * reach        # Weight Reach slider scales the area
    jointWeights, mask = compute_eyebrow_weights(mesh, joints, radius, hasOthers)
    jointWeights, mask = smooth_eyebrow_weights(mesh, joints, jointWeights, mask, smooth_iterations)

    layer = layers.add(EYEBROW_LAYER_NAME, force_empty=True)   # new layers go on top
    for jnt, weights in jointWeights.items():
        idx = indexByJoint.get(mc.ls(jnt, long=True)[0])
        if idx is not None:
            layer.set_weights(idx, weights)
    layer.set_weights(ngst.NamedPaintTarget.MASK, mask)
    return sum(1 for m in mask if m > 0)


def add_joints_to_selected_vertices(joint_radius=JOINT_RADIUS, control_radius=CONTROL_RADIUS, control_color=CONTROL_COLOR,
                                    mirror=False, weight_reach=WEIGHT_REACH,
                                    control_thickness=CONTROL_THICKNESS, smooth_iterations=SMOOTH_ITERATIONS,
                                    group_distance=GROUP_CONTROL_DISTANCE, group_rotation=(0.0, 0.0, 0.0), group_color=None,
                                    group_right_color=None, control_rotation=(0.0, 0.0, 0.0),
                                    control_rotation_mirror=True, control_distance=CONTROL_DISTANCE,
                                    control_base=CONTROL_NAME, group_base=GROUP_NAME, joint_base=JOINT_NAME):
    """Create one joint with a circle controller at the world position of each selected vertex.
    If a joint is selected too, every new joint is parented under it.
    If mirror is on, each joint also gets a copy on the other side of X (left <-> right).
    weight_reach sets how far the eyebrow weight spreads, and how gradually the mask fades out over that distance.
    group_color colors the group controls (None = same color as the controllers);
    group_right_color colors the right-side group control (None = same as group_color)."""
    if group_color is None:
        group_color = control_color
    if group_right_color is None:
        group_right_color = group_color
    selectionBefore = mc.ls(sl=True) or []   # remembered for the Reselect Previous Selection button
    verts, parentJoint = get_selected_vertices()
    if not verts:
        return []       # stop here, the user has already been warned
    _previousSelection[:] = selectionBefore

    meshes = []
    for vert in verts:
        mesh = vert.split(".")[0]                         # pCube1.vtx[3] -> pCube1
        if mesh not in meshes:
            meshes.append(mesh)

    joints = []
    controls = []
    sideControls = {}                                     # "L"/"R"/"C"/"" -> controllers on that side, for the group controls
    usedPositions = []                                    # where joints have been made, so mirroring doesn't stack two on one spot
    groupCtrls = []
    interactiveBound = []
    weightedCount = 0
    layerMeshes = []
    mc.undoInfo(openChunk=True)                           # one Ctrl+Z undoes every joint, control and the bind
    try:
        for i, vert in enumerate(verts, start=1):
            x, y, z = mc.pointPosition(vert, world=True)
            onCenter = abs(x) < MIRROR_CENTER_TOLERANCE
            if any(math.dist((x, y, z), p) < MIRROR_CENTER_TOLERANCE * 10 for p in usedPositions):
                continue                                  # this vertex already got a joint as the mirror of one on the other side
            usedPositions.append((x, y, z))

            if not mirror:
                baseName = "eyebrow_{:02d}".format(i)
            elif onCenter:
                baseName = "eyebrow_C_{:02d}".format(i)   # center joint, no mirror copy
            else:
                side, otherSide = ("L", "R") if x > 0 else ("R", "L")   # +X is the character's left
                baseName = "eyebrow_{}_{:02d}".format(side, i)

            jnt, ctrl = create_joint_with_control(baseName, (x, y, z), parentJoint, joint_radius, control_radius, control_color, control_thickness, control_rotation, control_rotation_mirror,
                                                  control_distance, control_base, joint_base)
            joints.append(jnt)
            controls.append(ctrl)
            sideControls.setdefault("" if not mirror else ("C" if onCenter else side), []).append(ctrl)

            if mirror and not onCenter:
                usedPositions.append((-x, y, z))
                mirrorName = "eyebrow_{}_{:02d}".format(otherSide, i)
                jnt, ctrl = create_joint_with_control(mirrorName, (-x, y, z), parentJoint, joint_radius, control_radius, control_color, control_thickness, control_rotation, control_rotation_mirror,
                                                  control_distance, control_base, joint_base)
                joints.append(jnt)
                controls.append(ctrl)
                sideControls.setdefault(otherSide, []).append(ctrl)

        #group controls: a flat border in front of the face around each eyebrow's controllers
        sides = [sd for sd in ("L", "R") if sd in sideControls]
        if not sides:
            #no mirroring (or only center joints): one group control around everything
            groupCtrls.append(create_group_control(group_control_name(group_base, ""), controls, controls,
                                                   control_radius, group_color, control_thickness, group_distance, group_rotation)[1])
        else:
            for i, sd in enumerate(sides):
                #center controllers sit between the brows - they go under the first side's group control,
                #but the border only goes around that side's own controllers so both borders match
                members = sideControls[sd] + (sideControls.get("C", []) if i == 0 else [])
                sideColor = group_right_color if sd == "R" else group_color
                groupCtrls.append(create_group_control(group_control_name(group_base, sd), members, sideControls[sd],
                                                       control_radius, sideColor, control_thickness, group_distance, group_rotation,
                                                       part=sd)[1])

        #bind the parent joint with Interactive Bind Skin (eyebrow joints come along as part of its hierarchy)
        if parentJoint:
            interactiveBound = interactive_bind_parent_joint(parentJoint, meshes)

        #weight the eyebrow joints and give them their own ngSkinTools layer - on every skinned mesh,
        #whether it was just bound above or was already skinned before
        skinnedMeshes = [m for m in meshes if find_skin_cluster(m)]
        ngst = load_ngskintools() if skinnedMeshes else None
        for mesh in skinnedMeshes:
            if ngst and ngst.get_layers_enabled(find_skin_cluster(mesh)):
                #already has layers: just add an Eyebrows layer on top
                weightedCount += add_eyebrow_layer_on_top(ngst, mesh, joints, control_radius, weight_reach, smooth_iterations)
                layerMeshes.append(mesh)
                continue

            #no layers yet: weight in the skin, then split into Base Weights + Eyebrows layers
            weightedCount += weight_eyebrow_joints(joints, [mesh], control_radius, weight_reach, smooth_iterations)
            if ngst and create_eyebrow_layer(ngst, mesh, joints, parentJoint):
                layerMeshes.append(mesh)
    finally:
        mc.undoInfo(closeChunk=True)
        _createdRig["joints"] = mc.ls(joints, uuid=True) or []   # UUIDs stay the same when the joints are renamed

    if not interactiveBound:
        mc.select(controls)                               # leave the selection alone when the interactive bind tool is active
    if parentJoint:
        print("Created {} eyebrow joint(s) with controls, parented under {}.".format(len(joints), parentJoint))
    else:
        print("Created {} eyebrow joint(s) with controls.".format(len(joints)))
    print("Made the group control(s): {}.".format(", ".join(groupCtrls)))
    if interactiveBound:
        print("Interactive Bind Skin: bound {} to {}. Adjust the volumes with the Interactive Skin Bind Tool.".format(
            parentJoint, ", ".join(interactiveBound)))
    elif not parentJoint:
        print("No parent joint selected, so no interactive skin bind was done.")
    if weightedCount:
        print("Weighted {} vertices to the eyebrow joints.".format(weightedCount))
    if layerMeshes:
        print("Made the ngSkinTools '{}' layer on {}.".format(EYEBROW_LAYER_NAME, ", ".join(layerMeshes)))
    elif meshes and not any(find_skin_cluster(m) for m in meshes):
        print("{} isn't skinned, so no ngSkinTools layer was made. Select a parent joint to bind it.".format(", ".join(meshes)))
    return joints


#what the last Rig Eyebrows click made, and what was selected before it.
#the shelf button re-runs this whole script, so keep the values from the last run instead of starting over
_createdRig = globals().get("_createdRig") or {"joints": []}
_previousSelection = globals().get("_previousSelection", [])


def find_eyebrow_rig(tracked_only=False):
    """The eyebrow joints, controller offset groups and group control offset groups to delete.
    Uses what the last Rig Eyebrows click made; if that's gone (e.g. a new Maya session), finds them by name.
    With tracked_only, only the last rig is used (nothing is found by name).
    Returns (joints, offsetGroups, groupControlGroups)."""
    joints = mc.ls(_createdRig["joints"], type="joint", long=True) or []   # UUIDs -> current names
    if not joints and tracked_only:
        return [], [], []
    if joints:
        #the controllers driving these joints (through the parent constraint under each joint)
        controls = []
        for jnt in joints:
            for con in mc.listRelatives(jnt, type="parentConstraint", fullPath=True) or []:
                controls += mc.parentConstraint(con, query=True, targetList=True) or []
    else:
        joints = get_eyebrow_joints(long=True)
        controls = get_eyebrow_controls()
    groups = []
    for ctrl in controls:
        parent = mc.listRelatives(ctrl, parent=True, fullPath=True)
        if parent and parent[0] not in groups:
            groups.append(parent[0])                      # the controller's _grp offset group (takes the control with it)

    #the group controls the controllers sit under
    #(when finding by name, that's every group control in the scene)
    allGroupCtrls = mc.ls(get_eyebrow_group_controls(), long=True) or []
    if _createdRig["joints"] and mc.ls(_createdRig["joints"]):
        groupCtrls = set()
        for grp in groups:
            parent = mc.listRelatives(grp, parent=True, fullPath=True)
            if parent and parent[0] in allGroupCtrls:
                groupCtrls.add(parent[0])
    else:
        groupCtrls = set(allGroupCtrls)
    groupCtrlGroups = []
    for gc in sorted(groupCtrls):
        outer = mc.listRelatives(gc, parent=True, fullPath=True)   # the group control's _grp offset group
        groupCtrlGroups.append(outer[0] if outer else gc)
    return joints, groups, groupCtrlGroups


def remove_eyebrow_layers(meshes):
    """Delete the ngSkinTools 'Eyebrows' layer from each mesh (if there is one)."""
    ngst = None
    for mesh in meshes:
        skin = find_skin_cluster(mesh)
        if not skin:
            continue
        ngst = ngst or load_ngskintools()
        if not ngst or not ngst.get_layers_enabled(skin):
            continue
        try:
            layers = ngst.init_layers(skin)
            for layer in layers.list():
                if layer.name == EYEBROW_LAYER_NAME:
                    layers.delete(layer)
        except Exception as e:
            print("Couldn't remove the '{}' layer from {} ({}).".format(EYEBROW_LAYER_NAME, mesh, e))


def delete_eyebrow_rig(confirm=True):
    """Delete the eyebrow joints and their controllers. The joints are taken out of any skin first,
    so their weight goes back to the other joints instead of leaving the mesh broken.
    With confirm=False (used by Reapply Changes) there are no pop-ups and only the last rig is deleted."""
    joints, groups, groupCtrlGroups = find_eyebrow_rig(tracked_only=not confirm)
    if not joints and not groups and not groupCtrlGroups:
        if not confirm:
            return
        mc.confirmDialog(title="Nothing to Delete", message="No eyebrow joints or controllers were found.",
                         button=["OK"], icon="information")
        return

    answer = "Delete" if not confirm else mc.confirmDialog(title="Delete Eyebrow Rig",
                              message="Delete {} eyebrow joint(s), {} controller(s) and {} group control(s)?".format(
                                  len(joints), len(groups), len(groupCtrlGroups)),
                              button=["Delete", "Cancel"], defaultButton="Cancel", cancelButton="Cancel", dismissString="Cancel",
                              icon="warning")
    if answer != "Delete":
        return

    mc.undoInfo(openChunk=True)                           # one Ctrl+Z brings everything back
    try:
        #every skin the eyebrow joints are in, and the meshes those skins are on
        skins = set()
        for jnt in joints:
            skins.update(mc.listConnections(jnt + ".worldMatrix", type="skinCluster") or [])
        meshes = []
        for skin in skins:
            for shape in mc.skinCluster(skin, query=True, geometry=True) or []:
                meshes += mc.listRelatives(shape, parent=True) or []
        remove_eyebrow_layers(meshes)

        #take the joints out of every skin they're in
        for skin in skins:
            influences = set(mc.ls(mc.skinCluster(skin, query=True, influence=True) or [], long=True))
            toRemove = [j for j in joints if j in influences]
            if toRemove and len(influences) > len(toRemove):  # a skin needs at least one joint left
                mc.skinCluster(skin, edit=True, removeInfluence=toRemove)

        existing = [n for n in groupCtrlGroups + groups + joints if mc.objExists(n)]
        #deleting a parent deletes its children too, so skip nodes that are already gone
        for node in sorted(existing, key=len, reverse=True):
            if mc.objExists(node):
                mc.delete(node)
    finally:
        mc.undoInfo(closeChunk=True)

    _createdRig["joints"] = []
    print("Deleted {} eyebrow joint(s), {} controller(s) and {} group control(s).".format(
        len(joints), len(groups), len(groupCtrlGroups)))


def reselect_previous_selection():
    """Select again what was selected right before the last Rig Eyebrows click."""
    if not _previousSelection:
        mc.confirmDialog(title="Nothing to Reselect", message="Rig some eyebrows first - the selection you had then is remembered here.",
                         button=["OK"], icon="information")
        return
    #vertices and joints that no longer exist are skipped
    existing = [s for s in _previousSelection if mc.objExists(s)]
    if not existing:
        _warn("Nothing from the previous selection exists anymore.")
        return
    mc.select(existing, replace=True)
    missing = len(_previousSelection) - len(existing)
    if missing:
        mc.warning("{} item(s) from the previous selection no longer exist.".format(missing))


#a label + slider + editable number box that stay in sync
class ValueSlider(QWidget):
    valueChanged = Signal(float)

    def __init__(self, label, startValue, minValue=0.1, maxValue=10.0, decimals=1):
        super().__init__()
        self.factor = 10 ** decimals            #QSlider only does whole numbers, so with 1 decimal 35 on the slider = 3.5
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)

        nameLabel = QLabel(label)
        nameLabel.setMinimumWidth(80)
        row.addWidget(nameLabel)

        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(round(minValue * self.factor), round(maxValue * self.factor))
        self.slider.setValue(round(startValue * self.factor))
        self.slider.valueChanged.connect(self.SliderChanged)
        row.addWidget(self.slider)

        #number box next to the slider - type a value or use the arrows
        self.spin = QDoubleSpinBox()
        self.spin.setRange(minValue, maxValue)
        self.spin.setDecimals(decimals)
        self.spin.setSingleStep(1.0 / self.factor)
        self.spin.setValue(startValue)
        self.spin.valueChanged.connect(self.SpinChanged)
        row.addWidget(self.spin)

    def GetValue(self):
        return self.spin.value()                # the number box is the source of truth

    def SetValue(self, value):
        """Show a value without firing valueChanged (for loading values, not editing)."""
        self.spin.blockSignals(True)
        self.slider.blockSignals(True)
        self.spin.setValue(value)
        self.slider.setValue(round(value * self.factor))
        self.spin.blockSignals(False)
        self.slider.blockSignals(False)

    def SliderChanged(self, value):
        self.spin.setValue(value / self.factor) # triggers SpinChanged

    def SpinChanged(self, value):
        self.slider.blockSignals(True)          # move the slider without bouncing back into the number box
        self.slider.setValue(round(value * self.factor))
        self.slider.blockSignals(False)
        self.valueChanged.emit(value)


#id of the Maya scriptJob that keeps the Selections boxes up to date. Kept from the last run of this script
#(the shelf button re-runs it), so a re-opened window can still find and kill the old window's job
_selectionJob = globals().get("_selectionJob")


def _kill_job(jobId):
    if jobId is not None and mc.scriptJob(exists=jobId):
        mc.scriptJob(kill=jobId, force=True)


def _kill_selection_job():
    global _selectionJob
    _kill_job(_selectionJob)
    _selectionJob = None


SELECTION_BOX_STYLE = "QLineEdit { background-color: #5a5a5a; }"   # grey background for the Selections boxes


def make_divider():
    """A thin horizontal line to separate sections of the window."""
    line = QFrame()
    line.setFrameShape(QFrame.Shape.HLine)
    line.setFrameShadow(QFrame.Shadow.Sunken)
    return line


#our class for the eyebrow rigger window
class EyebrowRiggerWidget(QMayaWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Eyebrow Rigger")

        #everything goes inside a scroll area, so the window can be made smaller than its contents and scrolled
        outerLayout = QVBoxLayout(self)
        outerLayout.setContentsMargins(0, 0, 0, 0)
        self.scrollArea = QScrollArea()
        self.scrollArea.setWidgetResizable(True)        # contents stretch to the window's width
        self.scrollArea.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)   # only scroll up/down
        self.scrollArea.setFrameShape(QFrame.Shape.NoFrame)
        outerLayout.addWidget(self.scrollArea)
        self.scrollContent = QWidget()
        self.scrollArea.setWidget(self.scrollContent)

        layout = QVBoxLayout(self.scrollContent)

        #header for the live selection info below
        selectionsHeader = QLabel("<b>Selections</b>")
        selectionsHeader.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(selectionsHeader)

        #shows which joint the eyebrow joints will be parented to - updates whenever the selection changes
        self.parentJointBox = self.AddReadOnlyBox(layout, "Parent Joint:", "none selected")

        #shows which geometry is selected (from the selected vertices or a selected mesh)
        self.bindGeometryBox = self.AddReadOnlyBox(layout, "Bind these to:", "no geometry selected")

        #shows how many vertices are selected (where the eyebrow joints will go)
        self.verticesBox = self.AddReadOnlyBox(layout, "Vertices:", "none selected")

        layout.addSpacing(6)
        layout.addWidget(make_divider())                # line between Selections and Attributes
        layout.addSpacing(6)

        #header for the size / color / mirror settings below
        attributesHeader = QLabel("<b>Edit Joint and Controllers</b>")
        attributesHeader.setAlignment(Qt.AlignmentFlag.AlignCenter)
        attributesHeader.setStyleSheet("QLabel { background-color: #5a5a5a; padding: 3px; }")   # grey title bar
        layout.addWidget(attributesHeader)

        self.jointSize = ValueSlider("Joint Size", JOINT_RADIUS)
        self.jointSize.valueChanged.connect(set_eyebrow_joint_radius)        # resize the joints that already exist too
        layout.addWidget(self.jointSize)

        self.controlSize = ValueSlider("Controller Size", CONTROL_RADIUS)
        self.controlSize.valueChanged.connect(set_eyebrow_control_radius)    # resize the controls that already exist too
        layout.addWidget(self.controlSize)

        #controller line thickness - drag the slider or type a number
        self.controlThickness = ValueSlider("Controller Thickness", CONTROL_THICKNESS, minValue=0.1, maxValue=20.0, decimals=1)
        self.controlThickness.setToolTip("Line thickness of the controller circles and group controls (1 = Maya's normal thin line).")
        self.controlThickness.valueChanged.connect(set_eyebrow_control_thickness)   # update the controls that already exist too
        layout.addWidget(self.controlThickness)

        #controller rotation - tucked in a dropdown so it doesn't clutter the window
        self.controlRotationToggle = QToolButton()
        self.controlRotationToggle.setText("Controller Rotation and Distance")
        self.controlRotationToggle.setCheckable(True)
        self.controlRotationToggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.controlRotationToggle.setArrowType(Qt.ArrowType.RightArrow)
        self.controlRotationToggle.setStyleSheet("QToolButton { border: none; }")
        self.controlRotationToggle.toggled.connect(self.ControlRotationToggled)
        layout.addWidget(self.controlRotationToggle)

        self.controlRotationPanel = QWidget()
        panelLayout = QVBoxLayout(self.controlRotationPanel)
        panelLayout.setContentsMargins(12, 0, 0, 0)    # indent so it reads as part of the dropdown

        #all controllers at once
        #mirror the controller rotation to the other side of the face
        self.mirrorRotationCheckBox = QCheckBox("Mirror Rotation to Other Side")
        self.mirrorRotationCheckBox.setToolTip("Checked: the right side gets the mirrored rotation, and rotating one controller "
                                               "also rotates its partner on the other brow. Unchecked: every controller turns the same way, "
                                               "and individual rotations only change the picked controller.")
        self.mirrorRotationCheckBox.setChecked(True)
        panelLayout.addWidget(self.mirrorRotationCheckBox)

        panelLayout.addWidget(QLabel("<i>All Controllers</i>"))
        self.controlRotation = []
        for axis in "XYZ":
            rotSlider = ValueSlider("Rotate " + axis, 0.0, minValue=-180.0, maxValue=180.0, decimals=1)
            rotSlider.setToolTip("Rotates every eyebrow controller circle around its joint (the right side is mirrored when "
                                 "Mirror Rotation is on). "
                                 "Only the circle turns - the joints don't move and the control's channels stay at 0.")
            rotSlider.valueChanged.connect(self.ControlRotationChanged)   # rotate the controllers that already exist too
            panelLayout.addWidget(rotSlider)
            self.controlRotation.append(rotSlider)

        #how far each controller circle sits in front of its joint (the joints don't move)
        self.controlDistance = ValueSlider("Distance", CONTROL_DISTANCE, minValue=0.0, maxValue=20.0, decimals=1)
        self.controlDistance.setToolTip("How far every controller circle sits in front of its joint (the face). "
                                        "Only the circle moves - the joints stay where they are.")
        self.controlDistance.valueChanged.connect(self.ControlDistanceChanged)   # move the controls that already exist too
        panelLayout.addWidget(self.controlDistance)

        resetAllRotationBtn = QPushButton("Reset All Rotations")
        resetAllRotationBtn.setToolTip("Turn every eyebrow controller circle back to facing the front (0, 0, 0).")
        resetAllRotationBtn.clicked.connect(self.ResetAllRotationsClicked)
        panelLayout.addWidget(resetAllRotationBtn)

        #one controller at a time - pick it in the list or select it in the viewport
        panelLayout.addSpacing(4)
        panelLayout.addWidget(QLabel("<i>Individual Controller</i>"))
        pickRow = QHBoxLayout()
        pickLabel = QLabel("Controller")
        pickLabel.setMinimumWidth(80)
        pickRow.addWidget(pickLabel)
        self.individualControlBox = QComboBox()
        self.individualControlBox.setToolTip("The controller to rotate or move on its own. Selecting a controller in the viewport picks it here too.")
        self.individualControlBox.currentTextChanged.connect(self.LoadIndividualRotation)
        pickRow.addWidget(self.individualControlBox, 1)
        refreshBtn = QPushButton("Refresh")
        refreshBtn.setToolTip("Update the list of controllers in the scene.")
        refreshBtn.clicked.connect(self.RefreshControllerList)
        pickRow.addWidget(refreshBtn)
        panelLayout.addLayout(pickRow)

        self.individualRotation = []
        for axis in "XYZ":
            rotSlider = ValueSlider("Rotate " + axis, 0.0, minValue=-180.0, maxValue=180.0, decimals=1)
            rotSlider.setToolTip("Rotates only the controller picked above (and its partner on the other side when "
                                 "Mirror Rotation is on). "
                                 "The All Controllers sliders override this when they're moved.")
            rotSlider.valueChanged.connect(self.IndividualRotationChanged)
            panelLayout.addWidget(rotSlider)
            self.individualRotation.append(rotSlider)

        self.individualDistance = ValueSlider("Distance", CONTROL_DISTANCE, minValue=0.0, maxValue=20.0, decimals=1)
        self.individualDistance.setToolTip("How far only the picked controller's circle sits in front of its joint (the face). "
                                           "Only the circle moves - the joint stays where it is. "
                                           "The All Controllers Distance slider overrides this when it's moved.")
        self.individualDistance.valueChanged.connect(self.IndividualDistanceChanged)
        panelLayout.addWidget(self.individualDistance)

        #copy the changed controller onto its partner on the other brow
        mirrorControlBtn = QPushButton("Mirror to Other Side")
        mirrorControlBtn.setToolTip("Copy the picked controller's circle (rotation, size and any edited CVs) onto its partner "
                                    "on the other side of the face, mirrored. If several eyebrow controllers are selected "
                                    "in the viewport, each of them is mirrored.")
        mirrorControlBtn.clicked.connect(self.MirrorControlBtnClicked)

        resetPickedRotationBtn = QPushButton("Reset Rotation")
        resetPickedRotationBtn.setToolTip("Turn the picked controller back to facing the front (0, 0, 0) - and its partner "
                                          "on the other side when Mirror Rotation is on.")
        resetPickedRotationBtn.clicked.connect(self.ResetPickedRotationClicked)

        individualBtnRow = QHBoxLayout()
        individualBtnRow.addWidget(mirrorControlBtn)
        individualBtnRow.addWidget(resetPickedRotationBtn)
        panelLayout.addLayout(individualBtnRow)
        self.controlRotationPanel.setVisible(False)    # closed until the arrow is clicked
        layout.addWidget(self.controlRotationPanel)

        #controller color - click the swatch to open Maya's color wheel
        self.controlColor = CONTROL_COLOR
        colorRow = QHBoxLayout()
        colorLabel = QLabel("Controller Color")
        colorLabel.setMinimumWidth(80)
        colorRow.addWidget(colorLabel)
        self.colorSwatch = QPushButton()
        self.colorSwatch.setToolTip("Click to pick a color")
        self.colorSwatch.clicked.connect(self.PickColor)
        colorRow.addWidget(self.colorSwatch)
        layout.addLayout(colorRow)
        self.UpdateColorSwatch()

        #joint name - press Enter to rename the joints already in the scene too
        self.jointNameBox = self.AddNameBox(layout, "Joint Name", JOINT_NAME,
                                            "Joints are named <name>_L_01_jnt, <name>_R_01_jnt, ... "
                                            "Press Enter to rename the joints already in the scene too.")
        self.jointNameBox.editingFinished.connect(self.JointNameChanged)

        #controller name - press Enter to rename the controllers already in the scene too
        self.controlNameBox = self.AddNameBox(layout, "Controller Name", CONTROL_NAME,
                                              "Controllers are named <name>_L_01_ctrl, <name>_R_01_ctrl, ... "
                                              "Press Enter to rename the controllers already in the scene too.")
        self.controlNameBox.editingFinished.connect(self.ControlNameChanged)

        #when checked, every new joint also gets a copy on the other side of the face
        self.mirrorCheckBox = QCheckBox("Mirror Joints (across X)")
        layout.addWidget(self.mirrorCheckBox)

        layout.addSpacing(6)
        layout.addWidget(make_divider())                # line between Attributes and Edit Skin Weight
        layout.addSpacing(6)

        #header for the skin weight settings below
        skinWeightHeader = QLabel("<b>Edit Skin Weight</b>")
        skinWeightHeader.setAlignment(Qt.AlignmentFlag.AlignCenter)
        skinWeightHeader.setStyleSheet("QLabel { background-color: #5a5a5a; padding: 3px; }")   # grey title bar
        layout.addWidget(skinWeightHeader)

        #how far each eyebrow joint's weight reaches across the face (1 = as far as the spacing between joints).
        #the mask fades out evenly over that whole distance, so this also sets how smooth the weighting is
        self.weightReach = ValueSlider("Weight Reach", WEIGHT_REACH, minValue=0.1, maxValue=5.0, decimals=1)
        self.weightReach.setToolTip("How far each joint's weight spreads, and how gradually it fades out. "
                                    "1 = the spacing between joints, 2 = twice as far and softer, 0.5 = half and tighter.")
        layout.addWidget(self.weightReach)

        #how many smoothing passes run over the eyebrow weights (0 = none, more = softer transitions)
        self.smoothIterations = ValueSlider("Smooth Iterations", SMOOTH_ITERATIONS, minValue=0, maxValue=30, decimals=0)
        self.smoothIterations.setToolTip("How many times the eyebrow weights are smoothed across the face. "
                                         "0 = no smoothing, higher = softer transitions between the eyebrow joints.")
        layout.addWidget(self.smoothIterations)

        layout.addSpacing(6)
        layout.addWidget(make_divider())                # line between Edit Skin Weight and Edit Group Control Attributes
        layout.addSpacing(6)

        #header for the group control settings below
        groupHeader = QLabel("<b>Edit Group Control Attributes</b>")
        groupHeader.setAlignment(Qt.AlignmentFlag.AlignCenter)
        groupHeader.setStyleSheet("QLabel { background-color: #5a5a5a; padding: 3px; }")   # grey title bar
        layout.addWidget(groupHeader)

        #group control name - press Enter to rename the group controls already in the scene too
        self.groupNameBox = self.AddNameBox(layout, "Group Name", GROUP_NAME,
                                            "Group controls are named <name>_L_group_ctrl and <name>_R_group_ctrl "
                                            "(or <name>_group_ctrl without mirroring). Press Enter to rename the ones in the scene too.")
        self.groupNameBox.editingFinished.connect(self.GroupNameChanged)

        #how far the flat eyebrow group curves sit in front of the face
        self.groupDistance = ValueSlider("Group Distance", GROUP_CONTROL_DISTANCE, minValue=0.0, maxValue=30.0, decimals=1)
        self.groupDistance.setToolTip("How far the eyebrow group curves sit in front of the front-most controller. "
                                      "Moves the group curves that already exist too.")
        self.groupDistance.valueChanged.connect(set_group_control_distance)   # move the group curves that already exist too
        layout.addWidget(self.groupDistance)

        #tilt of the eyebrow group curves (the right side gets the mirrored tilt)
        self.groupRotation = []
        for axis in "XYZ":
            rotSlider = ValueSlider("Group Rotate " + axis, 0.0, minValue=-180.0, maxValue=180.0, decimals=1)
            rotSlider.setToolTip("Rotates the eyebrow group curves around their middle (the right side is mirrored). "
                                 "Only the curve shape turns - the controllers under it stay where they are.")
            rotSlider.valueChanged.connect(self.GroupRotationChanged)   # rotate the group curves that already exist too
            layout.addWidget(rotSlider)
            self.groupRotation.append(rotSlider)

        #group control color - either follows the Controller Color or has its own
        self.groupColor = CONTROL_COLOR
        self.groupRightColor = CONTROL_COLOR
        self.groupSameColorCheckBox = QCheckBox("Same Color as Controllers")
        self.groupSameColorCheckBox.setToolTip("Checked: the group controls use the Controller Color. "
                                               "Unchecked: pick a separate Group Color below.")
        self.groupSameColorCheckBox.setChecked(True)
        self.groupSameColorCheckBox.toggled.connect(self.GroupColorModeChanged)
        layout.addWidget(self.groupSameColorCheckBox)

        #left and right group controls can each get their own color
        self.groupSeparateSidesCheckBox = QCheckBox("Color Left and Right Separately")
        self.groupSeparateSidesCheckBox.setToolTip("Checked: the left and right group controls each get their own color. "
                                                   "Unchecked: both use the same Group Color.")
        self.groupSeparateSidesCheckBox.toggled.connect(self.GroupColorModeChanged)
        layout.addWidget(self.groupSeparateSidesCheckBox)

        self.groupColorLabel, self.groupColorSwatch = self.AddColorRow(layout, "Group Color", self.PickGroupColor)
        self.groupRightColorLabel, self.groupRightColorSwatch = self.AddColorRow(layout, "Right Group Color", self.PickGroupRightColor)
        self.UpdateGroupColorWidgets()                  # start greyed out, following the Controller Color

        layout.addStretch()                             # extra room goes below the settings, not between the rows

        #the rig buttons are pinned below the scroll area, so they're always visible while the settings scroll
        self.buttonBar = QWidget()
        buttonLayout = QVBoxLayout(self.buttonBar)
        buttonLayout.setContentsMargins(9, 0, 9, 9)
        buttonLayout.addWidget(make_divider())          # line between the scrolling settings and the rig buttons

        #select vertices first, then click this
        addJointsBtn = QPushButton("Rig Eyebrows")
        addJointsBtn.clicked.connect(self.AddJointsBtnClicked)
        buttonLayout.addWidget(addJointsBtn)

        #rebuild the last rig with the current settings
        reapplyBtn = QPushButton("Reapply Changes")
        reapplyBtn.setToolTip("Delete the last eyebrow rig and build it again on the same joint and vertices, "
                              "using the settings in this window now.")
        reapplyBtn.clicked.connect(self.ReapplyBtnClicked)
        buttonLayout.addWidget(reapplyBtn)

        #undo-style helpers for the last rig
        helperRow = QHBoxLayout()
        reselectBtn = QPushButton("Reselect Previous Selection")
        reselectBtn.setToolTip("Select again the joint and vertices you had selected before the last Rig Eyebrows click.")
        reselectBtn.clicked.connect(reselect_previous_selection)
        helperRow.addWidget(reselectBtn)

        deleteBtn = QPushButton("Delete Joints && Controllers")   # && shows a single & on a Qt button
        deleteBtn.setToolTip("Delete the eyebrow joints and controllers (the last rig, or every eyebrow joint in the scene "
                             "if the last rig is gone). The joints are taken out of the skin first.")
        deleteBtn.clicked.connect(self.DeleteBtnClicked)
        helperRow.addWidget(deleteBtn)
        buttonLayout.addLayout(helperRow)
        outerLayout.addWidget(self.buttonBar)

        self.FitToContents()

        #fill the Selections boxes and keep them up to date - done last, once every widget they touch exists
        self.UpdateSelectionLabels()
        global _selectionJob
        _kill_selection_job()                           # remove the job from a previously opened window
        self.selectionJob = mc.scriptJob(event=["SelectionChanged", self.UpdateSelectionLabels])
        _selectionJob = self.selectionJob

    def FitToContents(self):
        """Open the window big enough to show everything, but never taller than the screen (scroll for the rest)."""
        hint = self.scrollContent.sizeHint()
        buttons = self.buttonBar.sizeHint()             # the pinned buttons are always shown under the scroll area
        screen = self.screen().availableGeometry()
        scrollBarWidth = self.scrollArea.verticalScrollBar().sizeHint().width()
        width = max(hint.width() + scrollBarWidth, buttons.width())
        self.resize(width, min(hint.height() + buttons.height(), int(screen.height() * 0.85)))

    def AddReadOnlyBox(self, layout, label, placeholder):
        """A label with an uneditable text box next to it. Returns the text box."""
        row = QHBoxLayout()
        nameLabel = QLabel(label)
        nameLabel.setMinimumWidth(80)
        row.addWidget(nameLabel)
        box = QLineEdit()
        box.setReadOnly(True)                           # can select/copy the text, but not type in it
        box.setStyleSheet(SELECTION_BOX_STYLE)          # grey background
        box.setPlaceholderText(placeholder)             # greyed out text shown when nothing is selected
        row.addWidget(box)
        layout.addLayout(row)
        return box

    def UpdateSelectionLabels(self):
        try:
            self.UpdateParentJointLabel()
            self.UpdateBindGeometryLabel()
            self.UpdateVerticesLabel()
            self.SyncIndividualControlWithSelection()
        except RuntimeError:
            self.KillOwnSelectionJob()                  # the window was deleted but its job is still running

    def UpdateBindGeometryLabel(self):
        meshes = []
        for item in mc.ls(sl=True) or []:
            node = item.split(".")[0]                   # pSphere1.vtx[3] -> pSphere1
            if node not in meshes and mc.listRelatives(node, shapes=True, type="mesh"):
                meshes.append(node)

        self.bindGeometryBox.setText(", ".join(meshes))  # empty -> shows the "no geometry selected" placeholder

    def UpdateVerticesLabel(self):
        verts = mc.filterExpand(mc.ls(sl=True) or [], sm=31, ex=True) or []   # 31 = polygon vertices
        if verts:
            self.verticesBox.setText("{} vertex selected".format(len(verts)) if len(verts) == 1
                                     else "{} vertices selected".format(len(verts)))
        else:
            self.verticesBox.setText("")                # empty -> shows the "none selected" placeholder

    def UpdateParentJointLabel(self):
        try:
            selJoints = mc.ls(sl=True, type="joint") or []
            if len(selJoints) > 1:
                self.parentJointBox.setText("{} joints selected - select only one".format(len(selJoints)))
                self.parentJointBox.setStyleSheet(SELECTION_BOX_STYLE + " QLineEdit { color: #e05050; }")   # red text so the problem stands out
            else:
                self.parentJointBox.setText(selJoints[0] if selJoints else "")   # empty -> shows "none selected"
                self.parentJointBox.setStyleSheet(SELECTION_BOX_STYLE)
        except RuntimeError:
            self.KillOwnSelectionJob()                  # the window was deleted but its job is still running

    def KillOwnSelectionJob(self):
        """Stop this window's selection job - and only this window's, so a newer window keeps updating."""
        global _selectionJob
        jobId = getattr(self, "selectionJob", None)
        _kill_job(jobId)
        if _selectionJob == jobId:
            _selectionJob = None
        self.selectionJob = None

    def closeEvent(self, event):
        self.KillOwnSelectionJob()                      # stop updating once the window is closed
        super().closeEvent(event)

    def GetControlColor(self):
        return self.controlColor

    def UpdateColorSwatch(self):
        self.colorSwatch.setStyleSheet("background-color: rgb({}, {}, {}); border: 1px solid black;".format(*self.controlColor))

    def AskForColor(self, startColor):
        """Open Maya's color editor (has the color wheel). Returns a 0-255 RGB tuple, or None if cancelled."""
        mc.colorEditor(rgbValue=[c / 255.0 for c in startColor])   # it works in 0-1, we store 0-255
        if not mc.colorEditor(query=True, result=True):
            return None                                     # user hit Cancel
        return tuple(int(round(c * 255)) for c in mc.colorEditor(query=True, rgb=True))

    def AddColorRow(self, layout, label, onClick):
        """A label with a color swatch button next to it. Returns (label, swatch)."""
        row = QHBoxLayout()
        nameLabel = QLabel(label)
        nameLabel.setMinimumWidth(80)
        row.addWidget(nameLabel)
        swatch = QPushButton()
        swatch.setToolTip("Click to pick a color")
        swatch.clicked.connect(onClick)
        row.addWidget(swatch)
        layout.addLayout(row)
        return nameLabel, swatch

    def PickColor(self):
        color = self.AskForColor(self.controlColor)
        if color is None:
            return
        self.controlColor = color
        self.UpdateColorSwatch()
        set_eyebrow_control_color(self.controlColor)        # recolor the controls that already exist too
        if self.groupSameColorCheckBox.isChecked():
            self.UpdateGroupColorWidgets()
            self.ApplyGroupColors()                         # colored together -> group controls follow

    def GetGroupColor(self):
        """Color of the group controls (the left one when left and right are colored separately)."""
        return self.controlColor if self.groupSameColorCheckBox.isChecked() else self.groupColor

    def GetGroupRightColor(self):
        """Color of the right group control."""
        separate = not self.groupSameColorCheckBox.isChecked() and self.groupSeparateSidesCheckBox.isChecked()
        return self.groupRightColor if separate else self.GetGroupColor()

    def UpdateGroupColorWidgets(self):
        """Grey out / relabel the group color options to match the checkboxes, and refresh the swatches."""
        ownColor = not self.groupSameColorCheckBox.isChecked()
        separate = ownColor and self.groupSeparateSidesCheckBox.isChecked()
        self.groupSeparateSidesCheckBox.setEnabled(ownColor)
        self.groupColorSwatch.setEnabled(ownColor)
        self.groupColorLabel.setText("Left Group Color" if separate else "Group Color")
        self.groupRightColorLabel.setEnabled(separate)
        self.groupRightColorSwatch.setEnabled(separate)
        style = "background-color: rgb({}, {}, {}); border: 1px solid black;"
        self.groupColorSwatch.setStyleSheet(style.format(*self.GetGroupColor()))
        self.groupRightColorSwatch.setStyleSheet(style.format(*self.GetGroupRightColor()))

    def ApplyGroupColors(self):
        set_group_control_color(self.GetGroupColor(), self.GetGroupRightColor())   # recolor the group controls that already exist

    def GroupColorModeChanged(self, _checked):
        self.UpdateGroupColorWidgets()
        self.ApplyGroupColors()

    def PickGroupColor(self):
        color = self.AskForColor(self.groupColor)
        if color is None:
            return
        self.groupColor = color
        self.UpdateGroupColorWidgets()
        self.ApplyGroupColors()

    def PickGroupRightColor(self):
        color = self.AskForColor(self.groupRightColor)
        if color is None:
            return
        self.groupRightColor = color
        self.UpdateGroupColorWidgets()
        self.ApplyGroupColors()

    def GetControlThickness(self):
        return self.controlThickness.GetValue()

    def AddJointsBtnClicked(self):
        add_joints_to_selected_vertices(self.jointSize.GetValue(), self.controlSize.GetValue(), self.GetControlColor(),
                                        self.mirrorCheckBox.isChecked(),
                                        self.weightReach.GetValue(), self.GetControlThickness(),
                                        int(self.smoothIterations.GetValue()), self.groupDistance.GetValue(),
                                        self.GetGroupRotation(), self.GetGroupColor(), self.GetGroupRightColor(),
                                        control_rotation=self.GetControlRotation(),
                                        control_rotation_mirror=self.mirrorRotationCheckBox.isChecked(),
                                        control_distance=self.controlDistance.GetValue(),
                                        control_base=self.GetControlName(), group_base=self.GetGroupName(),
                                        joint_base=self.GetJointName())
        if self.controlRotationPanel.isVisible():
            self.RefreshControllerList()                # new controllers show up in the Individual Controller list

    def ReapplyBtnClicked(self):
        """Delete the last rig and rig the same selection again with the current settings (one Ctrl+Z undoes it all)."""
        if not _previousSelection:
            mc.confirmDialog(title="Nothing to Reapply", message="Rig some eyebrows first - then change the settings and click Reapply Changes.",
                             button=["OK"], icon="information")
            return
        selection = [item for item in _previousSelection if mc.objExists(item)]
        if not selection:
            _warn("The joint and vertices from the last rig no longer exist.")
            return

        mc.undoInfo(openChunk=True)
        try:
            delete_eyebrow_rig(confirm=False)
            mc.select(selection, replace=True)
            self.AddJointsBtnClicked()
        finally:
            mc.undoInfo(closeChunk=True)

    def ControlRotationToggled(self, opened):
        """Open/close the Controller Rotation dropdown."""
        self.controlRotationToggle.setArrowType(Qt.ArrowType.DownArrow if opened else Qt.ArrowType.RightArrow)
        self.controlRotationPanel.setVisible(opened)
        if opened:
            self.RefreshControllerList()

    def GetControlRotation(self):
        return tuple(rotSlider.GetValue() for rotSlider in self.controlRotation)

    def ControlRotationChanged(self, _value):
        set_eyebrow_control_rotation(self.GetControlRotation(), self.mirrorRotationCheckBox.isChecked())
        self.LoadIndividualRotation()                   # the picked controller just got the new rotation too

    def RefreshControllerList(self):
        """Fill the Individual Controller list with the eyebrow controllers in the scene, keeping the current pick."""
        current = self.individualControlBox.currentText()
        controls = sorted(get_eyebrow_controls())
        self.individualControlBox.blockSignals(True)
        self.individualControlBox.clear()
        self.individualControlBox.addItems(controls)
        if current in controls:
            self.individualControlBox.setCurrentText(current)
        self.individualControlBox.blockSignals(False)
        self.LoadIndividualRotation()

    def SyncIndividualControlWithSelection(self):
        """When one eyebrow controller is selected in the viewport, pick it in the Individual Controller list."""
        panel = getattr(self, "controlRotationPanel", None)
        if panel is None or not panel.isVisible():
            return                                      # dropdown not built yet, or closed - nothing to update
        selected = [c for c in mc.ls(sl=True, type="transform") or [] if c in get_eyebrow_controls()]
        if len(selected) != 1:
            return
        if self.individualControlBox.findText(selected[0]) < 0:
            self.RefreshControllerList()                # a controller made since the list was filled
        self.individualControlBox.setCurrentText(selected[0])   # loads its rotation

    def LoadIndividualRotation(self, *_args):
        """Show the picked controller's current rotation on the Individual Controller sliders."""
        ctrl = self.individualControlBox.currentText()
        exists = bool(ctrl) and mc.objExists(ctrl)
        rotation = get_curve_rotation(ctrl) if exists else (0.0, 0.0, 0.0)
        for rotSlider, value in zip(self.individualRotation, rotation):
            rotSlider.SetValue(value)
        self.individualDistance.SetValue(get_control_distance(ctrl) if exists else 0.0)

    def IndividualRotationChanged(self, _value):
        ctrl = self.individualControlBox.currentText()
        if not ctrl or not mc.objExists(ctrl):
            return
        set_single_control_rotation(ctrl, tuple(rotSlider.GetValue() for rotSlider in self.individualRotation),
                                    self.mirrorRotationCheckBox.isChecked())

    def ResetAllRotationsClicked(self):
        """Every controller circle back to (0, 0, 0), and the All Controllers sliders back to 0."""
        for rotSlider in self.controlRotation:
            rotSlider.SetValue(0.0)                     # no valueChanged, so this doesn't rotate anything by itself
        mc.undoInfo(openChunk=True)                     # one Ctrl+Z brings the old rotations back
        try:
            set_eyebrow_control_rotation((0.0, 0.0, 0.0))
        finally:
            mc.undoInfo(closeChunk=True)
        self.LoadIndividualRotation()

    def ResetPickedRotationClicked(self):
        """The picked controller (and its partner, with Mirror Rotation on) back to (0, 0, 0)."""
        ctrl = self.individualControlBox.currentText()
        if not ctrl or not mc.objExists(ctrl):
            _warn("Pick a controller in the list (or select one in the viewport) to reset.")
            return
        mc.undoInfo(openChunk=True)
        try:
            set_single_control_rotation(ctrl, (0.0, 0.0, 0.0), self.mirrorRotationCheckBox.isChecked())
        finally:
            mc.undoInfo(closeChunk=True)
        self.LoadIndividualRotation()

    def AddNameBox(self, layout, label, default, tooltip):
        """A label with a text box that only accepts valid Maya names. Returns the text box."""
        row = QHBoxLayout()
        nameLabel = QLabel(label)
        nameLabel.setMinimumWidth(80)
        row.addWidget(nameLabel)
        box = QLineEdit(default)
        box.setValidator(QRegularExpressionValidator(QRegularExpression(r"[A-Za-z_][A-Za-z0-9_]*")))   # letters, numbers, _ (no leading number)
        box.setToolTip(tooltip)
        row.addWidget(box)
        layout.addLayout(row)
        return box

    def GetJointName(self):
        return self.jointNameBox.text() or JOINT_NAME   # empty box -> default

    def JointNameChanged(self):
        self.jointNameBox.setText(self.GetJointName())
        mc.undoInfo(openChunk=True)                     # one Ctrl+Z undoes the rename
        try:
            rename_eyebrow_joints(self.GetJointName())
        finally:
            mc.undoInfo(closeChunk=True)

    def GetControlName(self):
        return self.controlNameBox.text() or CONTROL_NAME   # empty box -> default

    def GetGroupName(self):
        return self.groupNameBox.text() or GROUP_NAME

    def ControlNameChanged(self):
        self.controlNameBox.setText(self.GetControlName())
        mc.undoInfo(openChunk=True)                     # one Ctrl+Z undoes the rename
        try:
            rename_eyebrow_controls(self.GetControlName())
        finally:
            mc.undoInfo(closeChunk=True)
        if self.controlRotationPanel.isVisible():
            self.RefreshControllerList()                # show the new names in the Individual Controller list

    def GroupNameChanged(self):
        self.groupNameBox.setText(self.GetGroupName())
        mc.undoInfo(openChunk=True)
        try:
            rename_group_controls(self.GetGroupName())
        finally:
            mc.undoInfo(closeChunk=True)

    def ControlDistanceChanged(self, distance):
        set_eyebrow_control_distance(distance)
        set_group_control_distance(self.groupDistance.GetValue())   # keep the group curves in front of the circles
        self.LoadIndividualRotation()                   # the picked controller just got the new distance too

    def IndividualDistanceChanged(self, distance):
        ctrl = self.individualControlBox.currentText()
        if not ctrl or not mc.objExists(ctrl):
            return
        set_control_distance(ctrl, distance)
        set_group_control_distance(self.groupDistance.GetValue())   # keep the group curves in front of the circles

    def MirrorControlBtnClicked(self):
        """Mirror the selected eyebrow controllers (or the picked one) onto their partners on the other side."""
        controls = get_eyebrow_controls()
        sources = [c for c in mc.ls(sl=True, type="transform") or [] if c in controls]
        if not sources:
            picked = self.individualControlBox.currentText()
            sources = [picked] if picked and mc.objExists(picked) else []
        if not sources:
            _warn("Pick a controller in the list (or select one in the viewport) to mirror.")
            return

        mirrored, skipped = [], []
        mc.undoInfo(openChunk=True)                     # one Ctrl+Z undoes the whole mirror
        try:
            for ctrl in sources:
                partner = mirror_control_shape(ctrl)
                (mirrored if partner else skipped).append("{} -> {}".format(ctrl, partner) if partner else ctrl)
        finally:
            mc.undoInfo(closeChunk=True)
        if mirrored:
            print("Mirrored: {}.".format(", ".join(mirrored)))
        if skipped:
            mc.warning("No partner on the other side for: {}.".format(", ".join(skipped)))

    def DeleteBtnClicked(self):
        delete_eyebrow_rig()
        if self.controlRotationPanel.isVisible():
            self.RefreshControllerList()                # deleted controllers leave the list

    def GetGroupRotation(self):
        return tuple(rotSlider.GetValue() for rotSlider in self.groupRotation)

    def GroupRotationChanged(self, _value):
        set_group_control_rotation(self.GetGroupRotation())

    #unique id so re-opening the tool replaces the old window instead of stacking a new one
    def GetWidgetHash(self):
        return "7c1e2f4a9b3d5e6f8a0b1c2d3e4f5a6b7c8d9e0f1a2b3c4d5e6f7a8b9c0d1e2f"


#show the eyebrow rigger window
EyebrowRiggerWidget().show()
