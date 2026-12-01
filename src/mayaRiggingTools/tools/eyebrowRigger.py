import maya.cmds as cmds

def is_only_vertices_selected():
    sel = cmds.ls(sl=True, fl=True) or []
    verts = cmds.filterExpand(sel, sm=31) or []
    return len(sel) > 0 and len(sel) == len(verts)

if is_only_vertices_selected():
    print("Only vertices are selected.")
else:
    cmds.warning("Select vertices only.")